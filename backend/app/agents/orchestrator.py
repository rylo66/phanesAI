import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from . import planner
from . import researcher, generator, verifier
from .registry import register, get_agent


ENV_CONTEXT = """Environment (must follow):
- Running locally on a Windows laptop (not a server).
- LLM backend: Ollama running locally.
- Do NOT assume Linux utilities (iptables/nftables/ufw/pyroute2/systemd) unless explicitly asked.
- For firewall tasks on Windows: prefer Windows Defender Firewall via PowerShell (NetSecurity) or netsh advfirewall.
- Do not perform destructive actions automatically; provide commands/scripts for the user to run.
"""


register("researcher", researcher.run)
register("generator", generator.run)
register("verifier", verifier.run)


RUNS_DIR = Path(__file__).resolve().parents[2] / "runs"


def _slug(text, max_len=40):
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text[:max_len] if text else "run"


def _event(event, data):
    return json.dumps({"event": event, "data": data}, ensure_ascii=False) + "\n"


def _write_run_file(payload):
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    name_hint = payload.get("plan", {}).get("goal") or payload.get("user_message") or "run"
    filename = f"{ts}_{_slug(name_hint)}.json"
    path = RUNS_DIR / filename
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _extract_verdict(text):
    if not text:
        return "UNKNOWN"
    for line in text.splitlines():
        cleaned = line.replace("*", "").strip()
        match = re.search(r"^Verdict\s*:\s*(PASS|WARN|FAIL)\s*$", cleaned, flags=re.IGNORECASE)
        if match:
            return match.group(1).upper()
    return "UNKNOWN"


def _has_serious_verification_failure(text):
    if not text:
        return False
    lowered = text.lower()
    serious_markers = [
        "safety: fail",
        "code robustness: fail",
        "command validity: fail",
        "requirement coverage: fail",
        "os/environment fit: fail",
    ]
    return any(marker in lowered for marker in serious_markers)


def _needs_regen(verifier_outputs):
    for out in verifier_outputs:
        verdict = _extract_verdict(out)
        if verdict == "FAIL":
            return True
        if _has_serious_verification_failure(out):
            return True
    return False


def _combine_verifier_feedback(verifier_outputs):
    chunks = []
    for i, out in enumerate(verifier_outputs, start=1):
        verdict = _extract_verdict(out)
        chunks.append(f"[Verifier #{i} Verdict={verdict}]\n{out}\n")
    return "\n".join(chunks).strip()


def _build_fallback_plan(user_message: str, reason: str | None = None) -> dict:
    note = "Planner fallback generated because the planner failed or returned an unusable plan."
    if reason:
        note += f" Reason: {reason}"

    return {
        "goal": user_message,
        "notes": [note],
        "tasks": [
            {
                "id": "GEN1",
                "agent": "generator",
                "title": "Generate requested project",
                "description": user_message,
                "inputs": [],
                "outputs": ["artifact"],
            },
            {
                "id": "VER1",
                "agent": "verifier",
                "title": "Verify generated result",
                "description": "Review the generated result for correctness, safety, and requirement coverage.",
                "inputs": ["GEN1_generator"],
                "outputs": ["verdict"],
            },
        ],
    }


def _coerce_plan_obj(value: Any) -> dict:
    if isinstance(value, dict):
        return value

    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("planner returned an empty string")
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
        return _build_fallback_plan(text)

    raise ValueError(f"planner returned unsupported type: {type(value).__name__}")


def _normalize_task(raw_task: Any, index: int) -> dict:
    if not isinstance(raw_task, dict):
        return {
            "id": f"GEN{index}",
            "agent": "generator",
            "title": f"Generated task {index}",
            "description": str(raw_task),
            "inputs": [],
            "outputs": ["artifact"],
        }

    task = dict(raw_task)

    agent = str(task.get("agent") or "").strip().lower()
    if agent not in {"researcher", "generator", "verifier"}:
        desc_text = " ".join(
            str(task.get(k, ""))
            for k in ("title", "description", "task", "summary")
        ).lower()
        if any(word in desc_text for word in ["verify", "review", "check", "validate", "audit"]):
            agent = "verifier"
        elif any(word in desc_text for word in ["research", "investigate", "analyze", "gather"]):
            agent = "researcher"
        else:
            agent = "generator"

    task_id = str(task.get("id") or "").strip() or f"{agent[:3].upper()}{index}"
    title = str(task.get("title") or task.get("name") or f"{agent.title()} task {index}").strip()
    description = str(
        task.get("description")
        or task.get("task")
        or task.get("prompt")
        or title
    ).strip()

    inputs = task.get("inputs") if isinstance(task.get("inputs"), list) else []
    outputs = task.get("outputs") if isinstance(task.get("outputs"), list) else []

    task["id"] = task_id
    task["agent"] = agent
    task["title"] = title
    task["description"] = description
    task["inputs"] = inputs
    task["outputs"] = outputs or ["output"]
    return task


def _normalize_plan_obj(plan_obj: Any, user_message: str) -> dict:
    base = _coerce_plan_obj(plan_obj)
    goal = str(base.get("goal") or base.get("objective") or user_message).strip() or user_message
    raw_tasks = base.get("tasks") if isinstance(base.get("tasks"), list) else []

    tasks = [_normalize_task(task, i + 1) for i, task in enumerate(raw_tasks)]

    if not tasks:
        return _build_fallback_plan(goal, "planner returned no usable tasks")

    if not any(t.get("agent") == "generator" for t in tasks):
        tasks.append(
            {
                "id": f"GEN{len(tasks) + 1}",
                "agent": "generator",
                "title": "Generate requested result",
                "description": goal,
                "inputs": [],
                "outputs": ["artifact"],
            }
        )

    if not any(t.get("agent") == "verifier" for t in tasks):
        gen_ids = [t["id"] for t in tasks if t.get("agent") == "generator"]
        tasks.append(
            {
                "id": f"VER{len(tasks) + 1}",
                "agent": "verifier",
                "title": "Verify generated result",
                "description": "Review the generated result for correctness, safety, and requirement coverage.",
                "inputs": [f"{gid}_generator" for gid in gen_ids],
                "outputs": ["verdict"],
            }
        )

    normalized = dict(base)
    normalized["goal"] = goal
    normalized["tasks"] = tasks
    return normalized


async def _plan_with_fallback(client, user_message: str) -> tuple[dict, str | None]:
    try:
        raw_plan = await planner.plan(client, user_message)
        normalized = _normalize_plan_obj(raw_plan, user_message)
        return normalized, None
    except Exception as e:
        return _build_fallback_plan(user_message, str(e)), str(e)


async def run_orchestrator(client, user_message):
    started_at = datetime.now().isoformat()

    plan_obj, planning_error = await _plan_with_fallback(client, user_message)
    tasks = plan_obj.get("tasks", [])
    goal = plan_obj.get("goal", user_message)

    context = {"ENVIRONMENT": ENV_CONTEXT, "USER_GOAL": goal}
    results = []

    if planning_error:
        results.append({
            "task_id": "PLAN0",
            "agent": "planner",
            "status": "error",
            "attempt": 1,
            "error": planning_error,
            "fallback_used": True,
        })

    researcher_tasks = [t for t in tasks if t.get("agent") == "researcher"]
    generator_tasks = [t for t in tasks if t.get("agent") == "generator"]
    verifier_tasks = [t for t in tasks if t.get("agent") == "verifier"]

    for t in researcher_tasks:
        tid = t["id"]
        try:
            out = await get_agent("researcher")(client, t, context, goal)
            context[f"{tid}_researcher"] = out
            results.append({"task_id": tid, "agent": "researcher", "status": "ok", "attempt": 1, "output": out})
        except Exception as e:
            results.append({"task_id": tid, "agent": "researcher", "status": "error", "attempt": 1, "error": str(e)})

    for t in generator_tasks:
        tid = t["id"]
        try:
            out = await get_agent("generator")(client, t, context, goal)
            context[f"{tid}_generator"] = out
            results.append({"task_id": tid, "agent": "generator", "status": "ok", "attempt": 1, "output": out})
        except Exception as e:
            results.append({"task_id": tid, "agent": "generator", "status": "error", "attempt": 1, "error": str(e)})

    verifier_outputs = []
    for t in verifier_tasks:
        tid = t["id"]
        try:
            out = await get_agent("verifier")(client, t, context, goal)
            verifier_outputs.append(out)
            context[f"{tid}_verifier"] = out
            results.append({"task_id": tid, "agent": "verifier", "status": "ok", "attempt": 1, "output": out})
        except Exception as e:
            results.append({"task_id": tid, "agent": "verifier", "status": "error", "attempt": 1, "error": str(e)})

    did_regen = False
    if verifier_tasks and _needs_regen(verifier_outputs):
        did_regen = True
        context["VERIFIER_FEEDBACK"] = _combine_verifier_feedback(verifier_outputs)

        for t in generator_tasks:
            tid = t["id"]
            try:
                out = await get_agent("generator")(client, t, context, goal)
                context[f"{tid}_generator"] = out
                results.append({"task_id": tid, "agent": "generator", "status": "ok", "attempt": 2, "output": out})
            except Exception as e:
                results.append({"task_id": tid, "agent": "generator", "status": "error", "attempt": 2, "error": str(e)})

        for t in verifier_tasks:
            tid = t["id"]
            try:
                out = await get_agent("verifier")(client, t, context, goal)
                context[f"{tid}_verifier"] = out
                results.append({"task_id": tid, "agent": "verifier", "status": "ok", "attempt": 2, "output": out})
            except Exception as e:
                results.append({"task_id": tid, "agent": "verifier", "status": "error", "attempt": 2, "error": str(e)})

    finished_at = datetime.now().isoformat()
    final = {
        "mode": "plan_execute_autofix",
        "meta": {"started_at": started_at, "finished_at": finished_at},
        "user_message": user_message,
        "environment": ENV_CONTEXT,
        "plan": plan_obj,
        "autofix": {"enabled": True, "triggered": did_regen},
        "results": results,
    }
    if planning_error:
        final["meta"]["planner_fallback_used"] = True
        final["meta"]["planner_error"] = planning_error
    final["meta"]["run_file"] = _write_run_file(final)
    return final


async def run_orchestrator_stream(client, user_message):
    started_at = datetime.now().isoformat()

    yield _event("start", {"message": user_message})
    yield _event("phase", {"name": "planning"})

    plan_obj, planning_error = await _plan_with_fallback(client, user_message)

    if planning_error:
        yield _event("error", {
            "agent": "planner",
            "task_id": "PLAN0",
            "stage": "planning",
            "error": planning_error,
            "fallback_used": True,
        })

    yield _event("plan", {"plan": plan_obj})

    tasks = plan_obj.get("tasks", [])
    goal = plan_obj.get("goal", user_message)

    context = {"ENVIRONMENT": ENV_CONTEXT, "USER_GOAL": goal}
    results = []

    if planning_error:
        results.append({
            "task_id": "PLAN0",
            "agent": "planner",
            "status": "error",
            "attempt": 1,
            "error": planning_error,
            "fallback_used": True,
        })

    researcher_tasks = [t for t in tasks if t.get("agent") == "researcher"]
    generator_tasks = [t for t in tasks if t.get("agent") == "generator"]
    verifier_tasks = [t for t in tasks if t.get("agent") == "verifier"]
    verifier_outputs = []

    if researcher_tasks:
        yield _event("phase", {"name": "research"})

    for t in researcher_tasks:
        tid = t["id"]
        title = t.get("title")
        yield _event("task_start", {"task_id": tid, "agent": "researcher", "title": title, "attempt": 1})
        try:
            out = await get_agent("researcher")(client, t, context, goal)
            context[f"{tid}_researcher"] = out
            payload = {"task_id": tid, "agent": "researcher", "status": "ok", "attempt": 1, "output": out}
            results.append(payload)
            yield _event("task_done", payload)
        except Exception as e:
            payload = {"task_id": tid, "agent": "researcher", "status": "error", "attempt": 1, "error": str(e)}
            results.append(payload)
            yield _event("task_done", payload)

    if generator_tasks:
        yield _event("phase", {"name": "generate"})

    for t in generator_tasks:
        tid = t["id"]
        title = t.get("title")
        yield _event("task_start", {"task_id": tid, "agent": "generator", "title": title, "attempt": 1})
        try:
            out = await get_agent("generator")(client, t, context, goal)
            context[f"{tid}_generator"] = out
            payload = {"task_id": tid, "agent": "generator", "status": "ok", "attempt": 1, "output": out}
            results.append(payload)
            yield _event("task_done", payload)
        except Exception as e:
            payload = {"task_id": tid, "agent": "generator", "status": "error", "attempt": 1, "error": str(e)}
            results.append(payload)
            yield _event("task_done", payload)

    if verifier_tasks:
        yield _event("phase", {"name": "verify"})

    for t in verifier_tasks:
        tid = t["id"]
        title = t.get("title")
        yield _event("task_start", {"task_id": tid, "agent": "verifier", "title": title, "attempt": 1})
        try:
            out = await get_agent("verifier")(client, t, context, goal)
            context[f"{tid}_verifier"] = out
            verifier_outputs.append(out)
            payload = {"task_id": tid, "agent": "verifier", "status": "ok", "attempt": 1, "output": out}
            results.append(payload)
            yield _event("task_done", payload)
        except Exception as e:
            payload = {"task_id": tid, "agent": "verifier", "status": "error", "attempt": 1, "error": str(e)}
            results.append(payload)
            yield _event("task_done", payload)

    did_regen = False
    if verifier_tasks and _needs_regen(verifier_outputs):
        did_regen = True
        context["VERIFIER_FEEDBACK"] = _combine_verifier_feedback(verifier_outputs)
        yield _event("phase", {"name": "autofix"})

        for t in generator_tasks:
            tid = t["id"]
            title = t.get("title")
            yield _event("task_start", {"task_id": tid, "agent": "generator", "title": title, "attempt": 2})
            try:
                out = await get_agent("generator")(client, t, context, goal)
                context[f"{tid}_generator"] = out
                payload = {"task_id": tid, "agent": "generator", "status": "ok", "attempt": 2, "output": out}
                results.append(payload)
                yield _event("task_done", payload)
            except Exception as e:
                payload = {"task_id": tid, "agent": "generator", "status": "error", "attempt": 2, "error": str(e)}
                results.append(payload)
                yield _event("task_done", payload)

        for t in verifier_tasks:
            tid = t["id"]
            title = t.get("title")
            yield _event("task_start", {"task_id": tid, "agent": "verifier", "title": title, "attempt": 2})
            try:
                out = await get_agent("verifier")(client, t, context, goal)
                context[f"{tid}_verifier"] = out
                payload = {"task_id": tid, "agent": "verifier", "status": "ok", "attempt": 2, "output": out}
                results.append(payload)
                yield _event("task_done", payload)
            except Exception as e:
                payload = {"task_id": tid, "agent": "verifier", "status": "error", "attempt": 2, "error": str(e)}
                results.append(payload)
                yield _event("task_done", payload)

    finished_at = datetime.now().isoformat()
    final = {
        "mode": "plan_execute_autofix_stream",
        "meta": {"started_at": started_at, "finished_at": finished_at},
        "user_message": user_message,
        "environment": ENV_CONTEXT,
        "plan": plan_obj,
        "autofix": {"enabled": True, "triggered": did_regen},
        "results": results,
    }
    if planning_error:
        final["meta"]["planner_fallback_used"] = True
        final["meta"]["planner_error"] = planning_error
    final["meta"]["run_file"] = _write_run_file(final)
    yield _event("final", {"result": final})
    yield _event("done", {"status": "complete", "autofix_triggered": did_regen, "run_file": final["meta"]["run_file"]})


async def run_agent_self_test(client):
    goal = "Agent self-test"
    context = {"ENVIRONMENT": ENV_CONTEXT, "USER_GOAL": goal}

    tests = [
        {"agent": "researcher", "task": {"id": "SELFTEST_R1", "agent": "researcher", "title": "Research self-test", "description": "Briefly summarize what this agent does.", "inputs": [], "outputs": ["summary"]}},
        {"agent": "generator", "task": {"id": "SELFTEST_G1", "agent": "generator", "title": "Generator self-test", "description": "Write one line of Python that prints hello.", "inputs": [], "outputs": ["code"]}},
        {"agent": "verifier", "task": {"id": "SELFTEST_V1", "agent": "verifier", "title": "Verifier self-test", "description": "Review this code: print('hello')", "inputs": ["code"], "outputs": ["verdict"]}},
    ]

    results = []
    for item in tests:
        agent_name = item["agent"]
        task = item["task"]
        try:
            fn = get_agent(agent_name)
            out = await fn(client, task, context, goal)
            results.append({"agent": agent_name, "status": "ok", "preview": (out[:200] + "...") if isinstance(out, str) and len(out) > 200 else out})
        except Exception as e:
            results.append({"agent": agent_name, "status": "error", "error": str(e)})

    all_ok = all(r["status"] == "ok" for r in results)
    return {"ok": all_ok, "results": results}
