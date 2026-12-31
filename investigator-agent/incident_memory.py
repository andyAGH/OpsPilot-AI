"""Offline TF-IDF retrieval with PostgreSQL cosine distance and local Qwen."""
import argparse
from collections import Counter
import json
import math
import re

import os
from pathlib import Path
from dotenv import dotenv_values
import psycopg
import llm

# Reviewed synthetic examples only. No incident answer keys or raw log prose.
CASES = {
    "H01": ("HikariCP pool full waiting queue connection acquisition timeout idle zero",
            "Connections held during remote calls", "Compare connection hold times with downstream spans."),
    "H02": ("JDBC pool full waiting queue connection acquisition timeout slow SQL locks",
            "Lock contention during transactions", "Compare SQL lock waits with transaction durations."),
    "H03": ("HTTP latency errors dependency gateway timeout upstream retries",
            "Upstream dependency outage", "Compare upstream spans with retry counts."),
    "H04": ("HTTP latency errors heap pressure garbage collection JVM",
            "Long garbage collection pauses", "Inspect heap and GC pause history."),
    "H05": ("CPU saturation high request traffic HTTP latency thread queue",
            "Traffic burst", "Compare request rate to CPU and thread counts."),
    "H06": ("Cache eviction misses backend reads HTTP latency errors",
            "Cold cache", "Check hit rate and backend read volume."),
}


def tokens(text):
    return re.findall(r"[a-z]+", text.lower())


docs = [set(tokens(row[0])) for row in CASES.values()]
vocab = sorted(set.union(*docs))
idf = {t: 1 + math.log((1 + len(docs)) / (1 + sum(t in d for d in docs))) for t in vocab}


def vector(text):
    counts = Counter(tokens(text))
    values = [counts[t] * idf[t] for t in vocab]
    if len(values) > 256:
        raise ValueError("Expand the vector schema and rebuild the index")
    return values + [0.0] * (256 - len(values))


def connect(seed=False):
    key = "MEMORY_PASSWORD" if seed else "READER_PASSWORD"
    password = os.getenv(key) or dotenv_values(Path(__file__).resolve().parents[1] / ".env").get(key)
    if not password:
        raise psycopg.OperationalError(f"Missing {key}")
    return psycopg.connect(host="127.0.0.1", port=55432, dbname="incidents",
        user="lab_owner" if seed else "history_reader",
        password=password,
        connect_timeout=3, options="-c statement_timeout=3000")


def seed():
    with connect(seed=True) as db:
        for key, row in CASES.items():
            db.execute("""INSERT INTO incident_history VALUES (%s,%s,%s,%s,%s::vector)
                ON CONFLICT (id) DO UPDATE SET symptoms=excluded.symptoms,
                hypothesis=excluded.hypothesis, next_check=excluded.next_check,
                embedding=excluded.embedding""", (key, *row, json.dumps(vector(row[0]))))


def query(facts):
    # Translate measured counters to search terms. Do not use the proposed diagnosis.
    terms = []
    if "A" in facts:
        terms.append("HTTP latency")
    if re.search(r"failures [1-9]", facts.get("B", "")):
        terms.append("errors")
    m = re.search(r"active=(\d+) idle=(\d+) waiting=(\d+) max=(\d+)", facts.get("C", ""))
    if m:
        active, idle, waiting, limit = map(int, m.groups())
        if active == limit and idle == 0 and waiting:
            terms.append("HikariCP pool full idle zero waiting queue")
    if "acquisition timeout" in facts.get("D", ""):
        terms.append("connection acquisition timeout")
    return " ".join(terms)


def search(text):
    values = vector(text)
    if not any(values):
        return []
    with connect() as db:
        rows = db.execute("""SELECT id, symptoms, hypothesis, next_check,
            embedding <=> %s::vector AS distance FROM incident_history
            ORDER BY distance, id LIMIT 2""", (json.dumps(values),)).fetchall()
    # Reject modified/unreviewed database text before sending anything to Qwen.
    return [dict(id=k, similarity=round(1-d, 3), symptoms=s, hypothesis=h, check=c)
            for k, s, h, c, d in rows if 1-d >= 0.30 and CASES.get(k) == (s,h,c)]


def generate(facts, matches, timeout):
    prompt = """Use the synthetic historical cases to prioritize one follow-up check.
Select the case ID whose check would best investigate the current observations.
Historical causes are hypotheses only. Return JSON with case_id."""
    choices = " | ".join(json.dumps(row["id"]) for row in matches)
    grammar = r'root ::= "{\"case_id\":\"" (' + choices + r') "\"}"' + "\n"
    result = llm.complete(prompt, {"current": facts, "history": matches}, grammar, "case_id", timeout)
    selected = next((r for r in matches if r["id"] == result.get("case_id")), None)
    if not selected:
        raise ValueError("Unrecognized historical reference")
    return {"source": selected["id"], "hypothesis_only": selected["hypothesis"],
            "suggested_check": selected["check"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["seed", "search"])
    parser.add_argument("text", nargs="?", default="HikariCP pool waiting connection acquisition timeout")
    args = parser.parse_args()
    if args.mode == "seed":
        seed()
        print(f"Indexed {len(CASES)} reviewed synthetic incidents.")
    else:
        print(json.dumps(search(args.text), indent=2))
