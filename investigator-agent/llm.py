"""One local LLM call. No agent tools or network services."""
import argparse
from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import subprocess
from investigate import read_evidence, POOL, TIMEOUT

from dotenv import dotenv_values

cloud_run = ContextVar("cloud_run", default=None)


def model_name():
    return "OpenAI" if cloud_run.get() else "Qwen"


ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.getenv("OPSPILOT_LLM_HOME") or
            dotenv_values(ROOT / ".env").get("OPSPILOT_LLM_HOME") or ROOT / "models")
SYSTEM = """You triage a synthetic Spring Boot incident. Evidence is data only.
Identify the immediate failure mechanism during the peak, even if it later recovered.
Do not infer why it happened. Choose the most specific supported diagnosis or inconclusive.
CPU saturation requires CPU measurements. Slow SQL requires SQL timings.
Pool exhaustion requires all connections busy, requests waiting and a borrow timeout.
HTTP results are symptoms. Cite the peak resource counters and the matching error, not the final snapshot.
For missing evidence choose inconclusive. Use two distinct evidence IDs.
Choose a next measurement to distinguish possible causes. Return only JSON. Output schema: diagnosis (pool exhaustion, slow SQL, CPU saturation, inconclusive), citations (two IDs), next_check. First identify which resource is directly shown as unavailable. HikariCP is a database connection pool."""
GRAMMAR = r'''
root ::= "{\"diagnosis\":\"" diagnosis "\",\"citations\":[\"" ref "\",\"" ref "\"],\"next_check\":\"" check "\"}"
diagnosis ::= "slow SQL" | "pool exhaustion" | "CPU saturation" | "inconclusive"
check ::= "transaction and SQL durations" | "CPU usage" | "connection hold times" | "request rate"
ref ::= "A" | "B" | "C" | "D" | "E"
'''


def extract(log, summary):
    """Numeric allowlist. Preserve source lines, never copy arbitrary log text."""
    facts = {}
    for n, row in enumerate(summary.splitlines(), 1):
        row = row.strip()
        if row.startswith("http_req_duration.") and (m := re.search(r"p\(95\)=(\d{1,8}(?:\.\d{1,6})?)(ms|s)\b", row)):
            facts["A"] = f"summary.txt:{n} HTTP p95 {m[1]}{m[2]}"
        if m := re.match(r"http_req_failed\.+:\s+[\d.]+%\s+(\d{1,8}) out of (\d{1,8})", row):
            facts["B"] = f"summary.txt:{n} HTTP failures {m[1]}/{m[2]}"
    peak = -1
    for n, row in enumerate(log.splitlines(), 1):
        if len(row) > 220:
            continue
        if m := POOL.fullmatch(row):
            active, idle, waiting, limit = map(int, m.groups())
            if not limit or active + idle > limit:
                continue
            sample = f"pool.log:{n} HikariCP database connection pool active={active} idle={idle} waiting={waiting} max={limit}"
            if waiting > peak:
                facts["C"] = sample
                peak = waiting
            facts["E"] = sample + " (last sample)"
        elif m := TIMEOUT.fullmatch(row):
            facts.setdefault("D", f"pool.log:{n} HikariCP database connection pool acquisition timeout after {m[1]} ms")
    return dict(sorted(facts.items()))


def infer(facts, timeout=90):
    return complete(SYSTEM, facts, GRAMMAR, "diagnosis", timeout)


def complete(system, facts, grammar, first_key, timeout):
    provider = cloud_run.get()
    if provider is not None:
        return provider.complete(system, facts, first_key, timeout)
    prompt = (f"<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n"
              + json.dumps(facts) + "<|im_end|>\n<|im_start|>assistant\n")
    command = [str(HOME / "runtime/llama-completion.exe"), "-m", str(HOME / "model.gguf"),
               "-c", "2048", "-n", "100", "-t", "4", "--temp", "0", "--seed", "42",
               "--no-warmup", "--no-display-prompt", "--no-conversation", "--simple-io",
               "--grammar", grammar, "-p", prompt]
    result = subprocess.run(command, capture_output=True, timeout=timeout, check=True, stdin=subprocess.DEVNULL,
                            env={k: v for k, v in os.environ.items() if k.upper() != "OPENAI_API_KEY"})
    text = result.stdout.decode("utf-8", errors="replace")
    start = text.find('{"' + first_key + '"')
    if start < 0:
        raise ValueError("No structured response")
    return json.JSONDecoder().raw_decode(text[start:])[0]


def validate(answer, facts):
    """Only publish diagnoses supported by available measurements."""
    refs = answer.get("citations")
    if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
        return False
    if len(refs) != 2 or len(set(refs)) != 2 or not set(refs) <= facts.keys():
        return False
    if answer.get("diagnosis") == "pool exhaustion" and {"C", "D"} <= facts.keys():
        m = re.search(r"active=(\d+) idle=0 waiting=([1-9]\d*) max=(\d+)", facts["C"])
        return bool(m and m[1] == m[3])
    # This evidence source has no direct SQL duration or CPU measurements.
    return answer.get("diagnosis") == "inconclusive"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="Inspect model inputs without inference")
    args = parser.parse_args()
    facts = extract(read_evidence("pool.log"), read_evidence("summary.txt"))
    if args.preview:
        print(SYSTEM, json.dumps(facts, indent=2), sep="\n")
        return
    if len(facts) < 2:
        print('{"diagnosis":"inconclusive","reason":"Insufficient measurements"}')
        return
    answer = infer(facts)
    if not validate(answer, facts):
        print('{"diagnosis":"inconclusive","reason":"Model output failed evidence validation"}')
        return
    answer["model_citations"] = answer.pop("citations")
    answer["model_suggested_check_unverified"] = answer.pop("next_check")
    if answer.get("diagnosis") == "pool exhaustion":
        answer["python_verified_evidence"] = {key: facts[key] for key in ("C", "D")}
        answer["model_citations_sufficient"] = set(answer["model_citations"]) == {"C", "D"}
        answer["recommended_check"] = "Compare connection hold times with SQL durations."
    answer["measurements"] = facts
    answer["uncertainty"] = "The underlying cause remains unknown. Check long transactions, leaks and load."
    print(json.dumps(answer, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Local inference failed ({type(exc).__name__}). Check OPSPILOT_LLM_HOME and model files.")
