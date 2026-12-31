"""OpsPilot: offline pool investigator. Run with python investigator-agent/investigate.py."""
import argparse
import json
import re
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[1] / "incident-simulator" / "evidence"
POOL = re.compile(r"\d{4}-\d\d-\d\dT[\d:.]+Z POOL active=(\d+) idle=(\d+) waiting=(\d+) max=(\d+)")
TIMEOUT = re.compile(r"java\.sql\.SQLTransientConnectionException: HikariPool-\d+ - Connection is not available, request timed out after (\d+)ms \(total=\d+, active=\d+, idle=\d+, waiting=\d+\)")


def read_evidence(name):
    # Only two fixed files. Never follow links into evaluation or execute log content.
    if name not in {"pool.log", "summary.txt"}:
        raise ValueError("Unknown evidence file")
    path = EVIDENCE / name
    if not path.exists():
        return ""
    if path.is_symlink() or path.resolve().parent != EVIDENCE or path.stat().st_size > 1_000_000:
        raise ValueError("Unexpected evidence location or size")
    return path.read_text(encoding="utf-8-sig", errors="replace")


def busy_group(samples):
    """One-dimensional k-means (k=2). Learn a split without using incident labels."""
    demand = [(active + waiting) / limit for _, active, _, waiting, limit in samples]
    if len(set(demand)) < 2:
        return []
    low, high = min(demand), max(demand)
    for _ in range(20):
        split = (low + high) / 2
        left = [x for x in demand if x <= split]
        right = [x for x in demand if x > split]
        if not left or not right:
            return []
        centers = sum(left) / len(left), sum(right) / len(right)
        if centers == (low, high):
            break
        low, high = centers
    return [row for row, x in zip(samples, demand) if x > (low + high) / 2]


def investigate(log, summary):
    evidence, samples, timeouts = [], [], []
    # Extract allowlisted numbers only. Log prose is untrusted.
    for line, text in enumerate(log.splitlines(), 1):
        if len(text) > 512:
            continue
        if match := POOL.fullmatch(text.strip()):
            active, idle, waiting, limit = map(int, match.groups())
            if limit and active + idle <= limit:
                samples.append((line, active, idle, waiting, limit))
        elif match := TIMEOUT.fullmatch(text.strip()):
            timeouts.append((line, int(match[1])))

    for line, text in enumerate(summary.splitlines(), 1):
        text = text.strip()
        if len(text) > 512:
            continue
        if text.startswith("http_req_duration.") and (m := re.search(r"p\(95\)=([\d.]+)(ms|s)\b", text)):
            evidence.append(f"summary.txt:{line} | HTTP p95 {m[1]}{m[2]}")
        if m := re.match(r"http_req_failed\.+:\s+([\d.]+)%\s+(\d+) out of (\d+)", text):
            evidence.append(f"summary.txt:{line} | HTTP failures {m[2]}/{m[3]} ({m[1]}%)")

    busy = busy_group(samples)
    if busy:
        evidence.append(f"pool.log:{busy[0][0]} | Higher-demand cluster: {len(busy)}/{len(samples)} samples")
    # High demand alone is not evidence of exhaustion. Check all samples, even
    # if the entire window is saturated and k-means cannot form two groups.
    saturated = [s for s in samples if s[1] == s[4] and s[2] == 0 and s[3] > 0]
    if busy:
        queued = sum(a == cap and w > 0 for _, a, _, w, cap in busy)
        evidence.append(f"pool.log:{busy[0][0]} | {queued}/{len(busy)} higher-demand samples show a full pool with a queue")
    if saturated:
        line, active, idle, waiting, limit = max(saturated, key=lambda s: s[3])
        evidence.append(f"pool.log:{line} | {active}/{limit} active, {idle} idle, {waiting} waiting")
    if timeouts:
        line, ms = timeouts[0]
        evidence.append(f"pool.log:{line} | Acquisition timeout after {ms} ms ({len(timeouts)} timeout lines)")
    if samples:
        line, active, idle, waiting, limit = samples[-1]
        evidence.append(f"pool.log:{line} | Final sample: {active}/{limit} active, {idle} idle, {waiting} waiting")

    diagnosis = "Inconclusive"
    if saturated and timeouts:
        diagnosis = "HikariCP connection pool exhaustion with acquisition timeouts"
    elif saturated:
        diagnosis = "Pool saturation observed; acquisition timeouts unconfirmed"
    elif timeouts:
        diagnosis = "Acquisition timeouts observed; pool saturation unconfirmed"
    recovered = bool(saturated and samples[-1][0] > saturated[-1][0]
                     and samples[-1][2] > 0 and samples[-1][3] == 0)
    return {
        "diagnosis": diagnosis,
        "evidence": evidence,
        "recovery": "Queue cleared and idle capacity returned in the last sample."
                    if recovered else "Recovery unconfirmed.",
        "uncertainty": "The underlying cause is unknown. Timeout lines lack timestamps, so individual HTTP failures cannot be matched.",
        "next_checks": [
            "Compare transaction and SQL durations to distinguish slow queries from connections held outside SQL.",
            "Check connection returns for leaks and compare arrival rates with healthy traffic before changing pool size.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = investigate(read_evidence("pool.log"), read_evidence("summary.txt"))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for key, value in report.items():
            print(key.replace("_", " ").upper())
            print("\n".join("  - " + item for item in value) if isinstance(value, list) else value)
            print()
