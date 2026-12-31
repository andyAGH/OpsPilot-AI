"""Session 9: bounded LangGraph investigation using an existing MCP session."""
from typing import TypedDict
import subprocess
import time

import anyio
from langgraph.graph import StateGraph, START, END
from langsmith import tracing_context
from mcp.shared.exceptions import McpError

import agent
import llm


class State(TypedDict, total=False):
    alert: str
    facts: dict[str, str]
    available: list[str]
    calls: list[str]
    selected: str
    answer: dict
    report: dict


def build_graph(call, remaining, choose=agent.select, diagnose=llm.infer, emit=print, use_memory=False):
    async def select_tool(s):
        names = s["available"]
        if len(names) == 1:
            name = names[0]
            actor = "Policy (only tool left)"
        else:
            req = await anyio.to_thread.run_sync(
                choose, s["alert"], dict(s["facts"]), tuple(names), remaining())
            if not isinstance(req, dict) or set(req) != {"tool"} or req["tool"] not in names:
                raise ValueError("Invalid or repeated tool")
            name, actor = req["tool"], llm.model_name()
        emit(f"select_tool | {actor} -> {name}")
        return {"selected": name}

    async def collect(s):
        name = s["selected"]
        if name not in s["available"] or name not in agent.TOOLS or len(s["calls"]) >= agent.MAX_TOOLS:
            raise ValueError("Tool denied")
        remaining()
        result = await call(name)
        emit(f"collect     | MCP {name} returned {sorted(result)}")
        return {"facts": {**s["facts"], **result}, "calls": s["calls"] + [name],
                "available": [n for n in s["available"] if n != name]}

    def route(s):
        # C is the peak pool snapshot. D is the acquisition timeout.
        if {"C", "D"} <= s["facts"].keys():
            return "diagnose"
        if s["available"] and len(s["calls"]) < agent.MAX_TOOLS:
            return "select_tool"
        return "verify"

    async def propose(s):
        emit(f"diagnose    | {llm.model_name()} evaluates collected observations")
        answer = await anyio.to_thread.run_sync(diagnose, dict(s["facts"]), remaining())
        return {"answer": answer}

    def verify(s):
        facts, answer = s["facts"], s.get("answer")
        report = {"diagnosis": "inconclusive", "tools": s["calls"], "observations": facts}
        if answer is None:
            report["reason"] = "Missing peak pool counts or acquisition timeout evidence."
        elif (isinstance(answer, dict) and answer.get("diagnosis") == "pool exhaustion"
              and llm.validate(answer, facts)):
            report.update(diagnosis="pool exhaustion", model_citations=answer["citations"],
                          verified_citations=["C", "D"],
                          uncertainty="The cause of prolonged connection use is unknown.",
                          next_check="Compare connection hold times with SQL durations and traffic.")
        else:
            report["reason"] = "No supported model diagnosis. Check SQL timings and CPU metrics."
        emit("verify      | " + report["diagnosis"])
        return {"report": report}

    async def history(s):
        import incident_memory as memory
        report = dict(s["report"])
        try:
            text = memory.query(s["facts"])
            matches = await anyio.to_thread.run_sync(memory.search, text)
            emit(f"retrieve    | {text} -> {[row['id'] for row in matches]}")
            report["historical_matches"] = matches
            if matches:
                emit(f"generate    | {llm.model_name()} selects a historical follow-up")
                report["historical_follow_up"] = await anyio.to_thread.run_sync(
                    memory.generate, s["facts"], matches, remaining())
        except (memory.psycopg.Error, OSError, ValueError, subprocess.SubprocessError) as error:
            report["memory_error"] = type(error).__name__
        return {"report": report}

    graph = StateGraph(State)
    graph.add_node("select_tool", select_tool)
    graph.add_node("collect", collect)
    graph.add_node("diagnose", propose)
    graph.add_node("verify", verify)
    graph.add_edge(START, "select_tool")
    graph.add_edge("select_tool", "collect")
    graph.add_conditional_edges("collect", route, ["select_tool", "diagnose", "verify"])
    graph.add_edge("diagnose", "verify")
    if use_memory:
        graph.add_node("history", history)
        graph.add_edge("verify", "history")
        graph.add_edge("history", END)
    else:
        graph.add_edge("verify", END)
    return graph.compile()


async def run(call, catalog, *, seconds=agent.SECONDS, **options):
    deadline = time.monotonic() + seconds

    def remaining():
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    initial = {"alert": agent.ALERT, "facts": {}, "calls": [],
               "available": [name for name in agent.TOOLS if name in catalog]}
    if not initial["available"]:
        return {"diagnosis": "inconclusive", "reason": "No approved tools"}
    try:
        with tracing_context(enabled=False), anyio.fail_after(seconds):
            graph = build_graph(call, remaining, **options)
            final = await graph.ainvoke(initial, config={"recursion_limit": 12})
            remaining()
            return final["report"]
    except (ValueError, TimeoutError, OSError, subprocess.SubprocessError, McpError) as error:
        reason = type(error).__name__
        if llm.cloud_run.get() and reason == "ProviderError":
            reason = str(error)
        return {"diagnosis": "inconclusive", "reason": reason}
