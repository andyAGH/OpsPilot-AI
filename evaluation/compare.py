"""Compare two matched benchmark reports without calling a model."""
import argparse
import json
from pathlib import Path


def compare(paths):
    reports = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    if len({r["fixture_sha256"] for r in reports}) != 1:
        raise ValueError("Different fixture fingerprints")
    keys = [[(row["case"], row["mode"]) for row in r["rows"]] for r in reports]
    if keys[0] != keys[1] or not keys[0] or len(set(keys[0])) != len(keys[0]):
        raise ValueError("Expected the same ordered cases and strategies in both runs")
    if any("error" in row for r in reports for row in r["rows"]):
        raise ValueError("A run failed. Inspect the raw report before comparing.")
    lines = [
        "# OpsPilot AI benchmark", "",
        "A correct result is either a supported diagnosis or an appropriate abstention. "
        "Exact grounding requires the original model to return both the right diagnosis and the expected citations.",
        "",
        "| Model | Strategy | Final correct | Raw correct | Exact grounding | Correct abstentions | Median s | Tools | Model calls | Est. API USD |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for report in reports:
        for mode, s in report["summary"].items():
            lines.append(f"| {report['model']} | {mode} | {s['final_correct']} | {s['raw_correct']} | "
                         f"{s['exact_grounding']} | {s['correct_abstentions']} | {s['median_seconds']} | "
                         f"{s['tools']} | {s['calls']} | {s['usd']:.6f} |")
    lines += ["", "## Individual trials", "",
              "A dash in the model column means the graph stopped before requesting a diagnosis.",
              "", "| Model | Case | Mode | Expected | Model | Cited | Final | Seconds |",
              "|---|---|---|---|---|---|---|---:|"]
    for report in reports:
        for row in report["rows"]:
            refs = ", ".join(row["citations"]) or "-"
            lines.append(f"| {report['model']} | {row['case']} | {row['mode']} | {row['expected']} | "
                         f"{row['raw'] or '-'} | {refs} | {row['final']} | {row['seconds']} |")
    lines += ["", "## Reading the results", "",
              "- Raw accuracy excludes skipped diagnosis calls. Final accuracy includes graph routing and Python validation.",
              "- Tool counts cover replayed diagnostic tools. The RAG strategy also makes one local pgvector query per case.",
              "- Single and RAG see all measurements. The agent selects observations through the Session 9 graph. MCP startup is excluded.",
              "- Only the recorded pool incident and synthetic variations are covered. The label concerns the failure mechanism, not why connections were held.",
              "- Each strategy ran once per case. Models ran concurrently, so timings are illustrative.",
              "- Local inference uses llama.cpp. Local hardware costs are excluded. Cloud cost uses standard uncached text rates and may differ from billing.",
              "", "Fixture SHA-256: " + reports[0]["fixture_sha256"]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs=2, type=Path)
    args = parser.parse_args()
    print(compare(args.runs))
