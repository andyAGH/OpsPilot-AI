"""Session 12. Replay fixed observations, keep labels out of model inputs."""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import time

import agent
import incident_memory as memory
import investigation_graph as graph
import llm
from openai_provider import CloudRun, MODEL

ROOT = llm.ROOT / "evaluation"
MODES = ("single", "rag", "agent")
ABSTAIN = "inconclusive"


def load_cases():
    inputs = json.loads((ROOT / "cases.json").read_text())
    labels = json.loads((ROOT / "labels.json").read_text())
    if inputs.keys() != labels.keys():
        raise ValueError("Mismatched case IDs")
    cases = {}
    for case, item in inputs.items():
        if item.get("recorded"):
            log = llm.read_evidence("pool.log")
            summary = llm.read_evidence("summary.txt")
        else:
            log, summary = "\n".join(item["pool"]), "\n".join(item["summary"])
        facts = llm.extract(log, summary)
        if not {"A", "B"} <= facts.keys() or not set(labels[case]["citations"]) <= facts.keys():
            raise ValueError("Missing fixture evidence for " + case)
        cases[case] = facts
    return cases, labels


class Budget:
    # Reserve 6000 input tokens including framing and 160 output tokens.
    # Standard uncached rates in USD per million. No SDK retries.
    def __init__(self):
        self.calls = 0
        self.spent = 0.0

    def reserve(self):
        if self.calls >= 35 or self.spent + 0.0068 > 0.25:
            raise RuntimeError("Batch budget reached")
        self.calls += 1
        self.spent += 0.0068


class MeteredRun(CloudRun):
    def __init__(self, budget):
        super().__init__()
        self.budget = budget

    def complete(self, instructions, payload, kind, timeout):
        if len((instructions + json.dumps(payload)).encode()) > 5000:
            raise ValueError("Oversized input")
        self.budget.reserve()
        return super().complete(instructions, payload, kind, timeout)


async def trial(facts, mode, budget):
    """Only the observations cross this boundary. No case ID or gold data."""
    cloud = MeteredRun(budget) if budget else None
    token = llm.cloud_run.set(cloud)
    start = time.perf_counter()
    calls, tools, matches = [], [], []
    answer = {}
    result = {}

    async def replay(name):
        tools.append(name)
        return {k: facts[k] for k in agent.TOOLS[name][2] if k in facts}

    def choose(*args):
        calls.append("select")
        return agent.select(*args)

    def diagnose(observed, timeout):
        nonlocal answer
        prompt = llm.SYSTEM + "\nAlert: " + agent.ALERT
        if matches:
            prompt += ("\nHistorical examples are hypotheses only. Cite current evidence IDs only.\n"
                       + json.dumps(matches))
        calls.append("diagnose")
        answer = llm.complete(prompt, observed, llm.GRAMMAR, "diagnosis", timeout)
        return answer

    try:
        if mode == "agent":
            report = await graph.run(replay, agent.TOOLS, choose=choose, diagnose=diagnose,
                                     emit=lambda _: None)
            if "observations" not in report:
                raise RuntimeError("Graph execution failed")
            result["final"] = report["diagnosis"]
        else:
            if mode == "rag":
                matches = memory.search(memory.query(facts))
            diagnose(facts, agent.SECONDS - (time.perf_counter() - start))
            result["final"] = answer["diagnosis"] if llm.validate(answer, facts) else ABSTAIN
        result.update(raw=answer.get("diagnosis"), citations=answer.get("citations", []))
    except Exception as exc:
        result["error"] = type(exc).__name__
    finally:
        llm.cloud_run.reset(token)
    result.update(seconds=round(time.perf_counter() - start, 3), tools=tools,
                  history=[m["id"] for m in matches], model_calls=len(calls))
    if cloud:
        result.update(requests=cloud.calls, input_tokens=cloud.input_tokens,
                      output_tokens=cloud.output_tokens,
                      usd=(cloud.input_tokens + 5 * cloud.output_tokens) / 1_000_000)
    else:
        result["usd"] = 0
    return result


def score(row, gold):
    expected = gold["expected"]
    ok = "error" not in row
    final = row.get("final")
    raw = row.get("raw")
    positive = expected != ABSTAIN
    refs = row.get("citations", [])
    return dict(expected=expected, correct=ok and final == expected,
                raw_correct=(raw == expected if ok and raw else None),
                false_diagnosis=ok and final not in (expected, ABSTAIN),
                abstained=ok and final == ABSTAIN,
                grounded=(ok and raw == expected and sorted(refs) == sorted(gold["citations"])
                          if positive else None))


def summarize(rows):
    totals = {}
    for mode in MODES:
        group = [r for r in rows if r["mode"] == mode]
        if not group:
            continue
        def count(key):
            values = [r[key] for r in group if r[key] is not None]
            return f"{sum(values)}/{len(values)}" if values else "n/a"
        negatives = [r for r in group if r["expected"] == ABSTAIN]
        totals[mode] = dict(final_correct=count("correct"), raw_correct=count("raw_correct"),
            exact_grounding=count("grounded"),
            correct_abstentions=f"{sum(r['abstained'] for r in negatives)}/{len(negatives)}",
            false_diagnoses=sum(r["false_diagnosis"] for r in group),
            errors=sum("error" in r for r in group),
            median_seconds=round(statistics.median(r["seconds"] for r in group), 3),
            tools=sum(len(r["tools"]) for r in group), calls=sum(r["model_calls"] for r in group),
            usd=round(sum(r["usd"] for r in group), 6))
    return totals


async def main(args):
    cases, labels = load_cases()
    if args.case:
        cases = {args.case: cases[args.case]}
    modes = args.modes
    budget = Budget() if args.provider == "openai" else None
    if budget and (not args.allow_paid or len(cases) * sum(3 if m == "agent" else 1 for m in modes) > 35):
        raise SystemExit("Paid runs require --allow-paid and at most 35 requests.")
    if "rag" in modes and not memory.search("pool waiting"):
        raise SystemExit("Seed the local memory database first")
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    file = out / f"{args.provider}-{name}.json"
    rows = []
    report = dict(model=MODEL if budget else "local llama.cpp", rows=rows,
                  fixture_sha256=hashlib.sha256(json.dumps([cases, labels, memory.CASES],
                  sort_keys=True).encode()).hexdigest())
    print(file.name, flush=True)
    for case, facts in cases.items():
        for mode in modes:
            row = await trial(facts, mode, budget)
            row.update(case=case, mode=mode, **score(row, labels[case]))
            rows.append(row)
            print(case, mode, row.get("raw"), "->", row.get("final"), row["seconds"],
                  row.get("error", ""), flush=True)
            report["summary"] = summarize(rows)
            file.write_text(json.dumps(report, indent=2), encoding="utf-8")
            if "error" in row:
                raise SystemExit("Stopped on execution error. Check the partial report.")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["local", "openai"], default="local")
    parser.add_argument("--allow-paid", action="store_true")
    parser.add_argument("--case")
    parser.add_argument("--modes", choices=MODES, nargs="+", default=MODES)
    asyncio.run(main(parser.parse_args()))
