import json
import os
import time
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from .agents.orchestrator import run_agent_self_test, run_orchestrator, run_orchestrator_stream
from .export_templates import build_template_manifest, infer_template_family
from .export_validator import ExportValidationError, build_validated_zip_from_manifest
from .project_builder import build_project_zip_from_result, extract_manifest_from_text

app = FastAPI()


def _parse_cors_origins() -> list[str]:
    raw = os.getenv(
        "PHANES_CORS_ALLOW_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3001,http://127.0.0.1:3001",
    )
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or ["http://localhost:3000"]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_cors_origins(),
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Phanes-Export-Mode", "X-Phanes-Export-Note"],
)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:latest")
OLLAMA_PROMPT_MODEL = os.getenv("OLLAMA_PROMPT_MODEL", "qwen3:8b")
EXPORT_MAX_ATTEMPTS = int(os.getenv("PHANES_EXPORT_MAX_ATTEMPTS", "2"))
EXPORT_STRICT = os.getenv("PHANES_EXPORT_STRICT", "1").lower() in {"1", "true", "yes"}
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("PHANES_OLLAMA_TIMEOUT_SECONDS", "600"))
OLLAMA_CONNECT_TIMEOUT_SECONDS = float(os.getenv("PHANES_OLLAMA_CONNECT_TIMEOUT_SECONDS", "15"))

SOFT_EXPORT_ERROR_PREFIXES = (
    "npm install failed:",
    "npm run build failed:",
    "Dependency install failed:",
    "Failed to create export test virtual environment:",
    "Strict Node validation is enabled but npm is not available",
)


def _is_runtime_only_validation_failure(validation: dict | None) -> bool:
    errors = validation.get("errors") if isinstance(validation, dict) else None
    if not errors or not isinstance(errors, list):
        return False
    return all(isinstance(item, str) and item.startswith(SOFT_EXPORT_ERROR_PREFIXES) for item in errors)


def _sanitize_header_value(value: str | None, limit: int = 180) -> str | None:
    if not value:
        return None
    cleaned = " ".join(str(value).split())
    if not cleaned:
        return None
    cleaned = cleaned.encode("ascii", "ignore").decode("ascii")
    return cleaned[:limit]


def _build_export_file_response(zip_path: Path, *, mode: str, note: str | None = None) -> FileResponse:
    headers = {"X-Phanes-Export-Mode": mode}
    safe_note = _sanitize_header_value(note)
    if safe_note:
        headers["X-Phanes-Export-Note"] = safe_note
    return FileResponse(
        path=zip_path,
        media_type="application/zip",
        filename=Path(zip_path).name,
        headers=headers,
    )


def _build_template_export_response(user_message: str, *, reason: str, strict: bool | None = None) -> Response:
    manifest = build_template_manifest(user_message)
    requested_strict = EXPORT_STRICT if strict is None else strict
    try:
        zip_path, validation_result = build_validated_zip_from_manifest(
            manifest,
            run_payload={
                "prompt": user_message,
                "export_mode": "template_fallback",
                "template_family": infer_template_family(user_message),
                "reason": reason,
                "strict_validation": requested_strict,
            },
            strict=requested_strict,
        )
        note = f"Starter template fallback used: {reason}"
        return _build_export_file_response(zip_path, mode="template-strict", note=note)
    except ExportValidationError as exc:
        if requested_strict and _is_runtime_only_validation_failure(exc.result.to_json()):
            zip_path, _ = build_validated_zip_from_manifest(
                manifest,
                run_payload={
                    "prompt": user_message,
                    "export_mode": "template_fallback",
                    "template_family": infer_template_family(user_message),
                    "reason": reason,
                    "strict_validation": False,
                },
                strict=False,
            )
            note = f"Starter template fallback used after skipping blocking install/build checks: {reason}"
            return _build_export_file_response(zip_path, mode="template-soft", note=note)
        return JSONResponse(
            _build_export_error_payload(
                error="Template fallback failed validation",
                stage="template_fallback_validation",
                detail=reason,
                validation=exc.result.to_json(),
            ),
            status_code=500,
        )


def _truncate_debug_text(value: str | None, limit: int = 4000) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "\n...[truncated]"


def _build_export_error_payload(*, error: str, stage: str, attempts: int | None = None, detail: str | None = None, validation: dict | None = None, stdout: str | None = None, stderr: str | None = None) -> dict:
    payload = {"error": error, "stage": stage, "strict_validation": EXPORT_STRICT}
    if attempts is not None:
        payload["attempts"] = attempts
    if detail:
        payload["detail"] = _truncate_debug_text(detail)
    if validation is not None:
        payload["validation"] = validation
    if stdout:
        payload["stdout"] = _truncate_debug_text(stdout)
    if stderr:
        payload["stderr"] = _truncate_debug_text(stderr)
    return payload


def _ndjson_event(event: str, data: dict) -> str:
    return json.dumps({"event": event, "data": data}, ensure_ascii=False) + "\n"


def _prompt_explicitly_requests_next(text: str) -> bool:
    lowered = (text or "").lower()
    return "next.js" in lowered or "nextjs" in lowered or "app router" in lowered


def _prompt_explicitly_requests_react(text: str) -> bool:
    lowered = (text or "").lower()
    return "react" in lowered and "next.js" not in lowered and "nextjs" not in lowered


def _prompt_is_game_like(text: str) -> bool:
    lowered = (text or "").lower()
    return any(token in lowered for token in ["game", "2d", "3d", "zombie", "waves", "wave-based", "round based", "round-based", "survive", "survival", "shooter", "enemy", "enemies", "player", "boss", "physics", "platformer", "rpg"])


def _prompt_is_canvas_like(text: str) -> bool:
    lowered = (text or "").lower()
    return any(token in lowered for token in ["canvas", "draw", "drawing", "paint", "whiteboard", "sprite", "animation", "animated"])


def _prompt_is_calculator_like(text: str) -> bool:
    lowered = (text or "").lower()
    return any(token in lowered for token in ["calculator", "calculate", "arithmetic", "equation", "math tool"])


def _prompt_is_site_like(text: str) -> bool:
    lowered = (text or "").lower()
    return any(token in lowered for token in ["website", "landing page", "marketing site", "blog", "docs site", "documentation site", "portfolio", "multi-page", "multipage", "content site"])


def _choose_default_web_stack(text: str) -> str:
    if _prompt_explicitly_requests_next(text):
        return "nextjs"
    if _prompt_explicitly_requests_react(text):
        return "react"
    if _prompt_is_game_like(text) or _prompt_is_canvas_like(text) or _prompt_is_calculator_like(text):
        return "react"
    if _prompt_is_site_like(text):
        return "nextjs"
    return "react"


def _latest_successful_agent_output(result: dict[str, Any], agent_name: str) -> str:
    outputs = [
        item.get("output", "")
        for item in result.get("results", [])
        if item.get("agent") == agent_name and item.get("status") == "ok" and item.get("output")
    ]
    return outputs[-1] if outputs else ""



def _build_run_context_block(result: dict[str, Any] | None) -> str:
    if not isinstance(result, dict):
        return ""

    plan = result.get("plan") if isinstance(result.get("plan"), dict) else {}
    planner_notes = plan.get("notes") if isinstance(plan.get("notes"), list) else []
    assumptions = plan.get("assumptions") if isinstance(plan.get("assumptions"), list) else []
    generator_output = _truncate_debug_text(_latest_successful_agent_output(result, "generator"), limit=12000)
    verifier_output = _truncate_debug_text(_latest_successful_agent_output(result, "verifier"), limit=6000)

    parts = [
        "Run artifact context (use this as the source of truth for export; do not restart from the raw prompt if these details are more specific):",
        f"- Original goal: {result.get('user_message') or ''}",
    ]

    if plan.get("goal"):
        parts.append(f"- Planned goal: {plan.get('goal')}")
    if planner_notes:
        parts.append("- Planner notes:")
        parts.extend(f"  - {str(note)}" for note in planner_notes[:8])
    if assumptions:
        parts.append("- Planner assumptions:")
        parts.extend(f"  - {str(item)}" for item in assumptions[:8])
    if generator_output:
        parts.extend(["", "Latest generator output:", generator_output])
    if verifier_output:
        parts.extend(["", "Latest verifier output:", verifier_output])

    return "\n".join(parts).strip()



def _resolve_run_file_path(run_file: str | None) -> Path | None:
    if not run_file:
        return None

    candidate = Path(run_file)
    if candidate.is_file():
        return candidate

    runs_dir = Path(__file__).resolve().parents[1] / "runs"
    alt = runs_dir / candidate.name
    if alt.is_file():
        return alt
    return None



def _load_run_result(run_file: str | None) -> dict[str, Any] | None:
    path = _resolve_run_file_path(run_file)
    if path is None:
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return loaded if isinstance(loaded, dict) else None



def _build_export_prompt(user_message: str, validation_feedback: str | None = None, run_result: dict[str, Any] | None = None) -> str:
    feedback_block = ""
    if validation_feedback:
        feedback_block = f"""
Previous export attempt failed validation.
You MUST fix every issue below and regenerate the ENTIRE project manifest from scratch.
Do not explain the fixes.
Do not return partial patches.

Validation feedback:
{validation_feedback}

"""

    run_context_block = _build_run_context_block(run_result)
    if run_context_block:
        run_context_block += "\n\n"

    return f"""
You are generating a runnable software project.

Return ONLY valid JSON.
Do not use markdown.
Do not add explanation.
Do not wrap the JSON in backticks.

Required schema:
{{
  "project_name": "string",
  "project_type": "python|fastapi|nextjs|react|node|generic",
  "summary": "string",
  "run_instructions": ["string"],
  "files": [
    {{
      "path": "relative/file/path.ext",
      "content": "full file contents"
    }}
  ]
}}

General rules:
- "files" must be a non-empty array.
- Every file must have both "path" and "content".
- Use only relative file paths.
- You can generate complete local projects across common categories such as websites, web apps, browser games, dashboards, utilities, APIs, and scripts.
- Paths are relative to the project root. Never prefix file paths with the project_name folder.
- Include all files needed to run the project.
- Include README.md with setup/run instructions.
- Target a local Windows laptop environment unless the user explicitly asked otherwise.
- Do not leave placeholders like TODO or "add code here".
- Generated code must parse/build cleanly.
- README commands must match the actual files you generate.
- Python/FastAPI projects must include requirements.txt.
- Next.js/React/Node projects must include package.json with real scripts.

Architecture selection rules:
- Choose the simplest architecture that satisfies the request.
- For simple local web apps, calculators, games, canvas apps, interactive tools, forms, CRUD tools, dashboards, and trackers that do not explicitly require backend persistence or API routes, prefer a plain React client app.
- Use Next.js only when the user explicitly asks for Next.js or the project clearly benefits from multi-page routing, App Router structure, or a content-heavy website layout.
- Do not generate an API layer for simple local MVPs unless the user explicitly asks for backend persistence or server-side logic.
- For simple local client apps, prefer browser-side state over an unnecessary backend.

React client rules:
- Plain React exports should use a coherent client-app structure.
- Prefer a Vite-style React app with:
  - package.json
  - index.html
  - src/main.jsx (or src/main.js / ts / tsx)
  - src/App.jsx (or App.js / ts / tsx)
- package.json scripts for Vite React must include:
  - "dev": "vite"
  - "build": "vite build"
  - "preview": "vite preview"
- package.json must include react and react-dom.
- Do not mix plain React with Next.js app/pages files.

Next.js rules:
- Use Next.js only when it clearly fits the request or was explicitly requested.
- Next.js exports should include:
  - package.json
  - app/layout.jsx or app/layout.tsx, or pages/_app.jsx when using the pages router
  - app/page.jsx or app/page.tsx, or pages/index.jsx / src/pages/index.jsx
- package.json scripts must be:
  - "dev": "next dev"
  - "build": "next build"
  - "start": "next start"
- package.json must include next, react, and react-dom.
- Do not include a root index.html file in a Next.js export.
- Do not include public/index.html as the app entry in a Next.js export.
- Do not include src/main.jsx or src/index.js in a Next.js export.
- Keep simple apps client-side unless server features were explicitly requested.

Web app quality rules:
- For React/Next.js/Node web apps, generate a COMPLETE runnable app, not a landing page shell.
- Match the app shape to the request: dashboards should feel like dashboards, forms should have input flows, games should be immediately playable, and sites should include real visible sections.
- The main requested feature must be mounted on the home screen and visible on first run.
- The user must be able to perform the main task immediately after opening the app.
- Do not create unused components.
- Do not claim login, auth, database, or account features unless those are actually implemented in code.
- The initial screen must demonstrate the requested functionality, not just a welcome message.

Calculator rules:
- For a simple calculator app, generate a usable single-screen client app.
- Include:
  - a visible display
  - number buttons
  - operator buttons
  - equals
  - clear
  - computed output shown on screen
- Use safe calculation logic.
- Do not use eval().

Browser game rules:
- For simple browser games, generate a client-side game.
- The first screen must show the playable game area immediately.
- Keep it self-contained in the browser.
- Do not add auth, databases, or backend APIs unless explicitly requested.
- Prefer React client code and browser APIs such as canvas, requestAnimationFrame, and client-side state when appropriate.

Tracker rules:
- If the user asks for a tracker app, it must include:
  - at least one user input form
  - at least one submit/add/save button
  - local state updates for tracked values
  - a rendered total, summary, dashboard, or list of entries
  - a usable first-screen core flow
  - edit or delete for entries

{feedback_block}{run_context_block}User request:
{user_message}
""".strip()


async def _repair_export_manifest(client: httpx.AsyncClient, bad_output: str, parse_error: str) -> str:
    repair_prompt = f"""
You repair malformed project manifest output.

Return ONLY valid JSON.
Do not use markdown.
Do not add explanation.
Do not wrap the JSON in backticks.

Required schema:
{{
  "project_name": "string",
  "project_type": "python|fastapi|nextjs|react|node|generic",
  "summary": "string",
  "run_instructions": ["string"],
  "files": [
    {{
      "path": "relative/file/path.ext",
      "content": "full file contents"
    }}
  ]
}}

Rules:
- Preserve the intended project and file contents as closely as possible.
- Every item in "files" must be an object with "path" and "content".
- "content" must always be a valid JSON string.
- Escape quotes, backslashes, and newlines correctly.
- Return one single valid JSON object only.

Parse error:
{parse_error}

Malformed manifest:
{bad_output}
""".strip()

    req_json = {"model": OLLAMA_MODEL, "prompt": repair_prompt, "stream": False, "format": "json", "options": {"temperature": 0.0, "top_p": 0.9}}
    r = await client.post(f"{OLLAMA_URL}/api/generate", json=req_json)
    r.raise_for_status()
    return (r.json().get("response") or "").strip()


async def _generate_export_manifest(client: httpx.AsyncClient, user_message: str, validation_feedback: str | None = None, run_result: dict[str, Any] | None = None) -> tuple[str, dict]:
    export_prompt = _build_export_prompt(user_message, validation_feedback=validation_feedback, run_result=run_result)
    req_json = {"model": OLLAMA_MODEL, "prompt": export_prompt, "stream": False, "format": "json", "options": {"temperature": 0.15 if validation_feedback else 0.2, "top_p": 0.9}}
    r = await client.post(f"{OLLAMA_URL}/api/generate", json=req_json)
    r.raise_for_status()
    raw = (r.json().get("response") or "").strip()

    try:
        manifest = extract_manifest_from_text(raw)
        return raw, manifest
    except Exception as first_error:
        repaired_raw = await _repair_export_manifest(client, raw, str(first_error))
        try:
            manifest = extract_manifest_from_text(repaired_raw)
            return repaired_raw, manifest
        except Exception as second_error:
            raise ValueError("Could not parse project manifest even after repair pass. " f"First error: {first_error}. Second error: {second_error}")


def _build_prompt_refiner_system_prompt() -> str:
    return """
You rewrite rough software and app ideas into strong build-ready prompts for a code generator.

Goal:
- Produce a prompt that can be sent directly to a code generator.
- Stay close to the user's original request.
- Default to a runnable MVP.
- Prefer the simplest architecture that satisfies the request.
- Prefer web apps unless the user explicitly asks for mobile or desktop.

Output format:
Final prompt:
<the rewritten prompt>

Assumptions:
- <short bullet list>

Optional upgrades:
- <short bullet list>

Rules:
- Do not ask follow-up questions.
- Do not over-expand the scope.
- Do not switch platforms. If the user says web, keep it web.
- Do not add AI, machine learning, authentication, accounts, payments, analytics, databases, or APIs unless requested.
- Use sensible defaults when details are missing.
- Keep the final prompt implementation-oriented and concrete.
- For app requests, make sure the prompt asks for a runnable local MVP.
- Prefer plain React client apps for simple local interactive tools, calculators, browser games, canvas apps, and single-screen utilities.
- Use Next.js only when the user explicitly asks for it or the project clearly benefits from multi-page routing or a content-heavy website structure.
- For browser game requests, require:
  - a playable game area visible on first load
  - client-side state
  - no unnecessary backend
  - a runnable MVP loop
- For calculator requests, require:
  - a visible display
  - number and operator controls
  - equals
  - clear
  - a computed result
  - no eval()
- For tracker apps, require:
  - at least one form or input
  - at least one add/save/submit action
  - visible totals, summaries, dashboards, or lists
  - a usable first-screen core flow
  - all files needed to run locally
  - edit or delete for entries
- Keep the response plain text only.
""".strip()


def _build_local_prompt_fallback(user_message: str) -> str:
    raw = (user_message or "").strip()
    lower = raw.lower()
    explicitly_mobile = any(x in lower for x in ["mobile", "ios", "android", "react native", "flutter"])
    explicitly_desktop = any(x in lower for x in ["desktop", "electron"])
    stack = _choose_default_web_stack(raw)

    if explicitly_mobile:
        platform_label = "mobile app"
        stack_hint = "Use the simplest mobile architecture that fits the request."
    elif explicitly_desktop:
        platform_label = "desktop app"
        stack_hint = "Use the simplest desktop architecture that fits the request."
    else:
        platform_label = "web app"
        stack_hint = "Implement it as a Next.js App Router web app." if stack == "nextjs" else "Implement it as a plain React client app."

    final_prompt = f"Build a runnable {platform_label} for this request: {raw}. {stack_hint} "
    final_prompt += "Keep the scope focused on a usable MVP and make the main requested feature visible on first run. "

    if _prompt_is_calculator_like(raw):
        final_prompt += "Include a visible display, number buttons, operator buttons, equals, clear, and safe calculation logic without eval(). "
    if _prompt_is_game_like(raw) or _prompt_is_canvas_like(raw):
        final_prompt += "Show the playable game or interactive area on first load, keep it fully client-side, and avoid unnecessary backend logic. "

    final_prompt += "Include all files needed to run locally and provide a README with setup and run instructions. Do not add authentication, databases, APIs, or advanced features unless explicitly requested."

    assumptions = []
    if not explicitly_mobile and not explicitly_desktop:
        assumptions.append("- Web app by default")
        assumptions.append("- Next.js App Router only when it clearly fits" if stack == "nextjs" else "- Plain React client app by default for interactive local tools")
    assumptions.extend(["- Runnable MVP first", "- No auth unless requested", "- No database or API unless requested", "- Local state is acceptable for the first version"])

    upgrades = []
    if _prompt_is_game_like(raw):
        upgrades.extend(["- Add more enemy types after the base loop works", "- Add progression, pickups, and polish after the MVP works", "- Add persistence only if needed"])
    else:
        upgrades.extend(["- Add polish after the core flow works", "- Add persistence only if needed", "- Add secondary features after the main feature is solid"])

    return "\n".join(["Final prompt:", final_prompt.strip(), "", "Assumptions:", *assumptions, "", "Optional upgrades:", *upgrades]).strip()


class ChatIn(BaseModel):
    message: str
    run_file: str | None = None


client: Optional[httpx.AsyncClient] = None


@app.on_event("startup")
async def startup():
    global client
    client = httpx.AsyncClient(timeout=httpx.Timeout(OLLAMA_TIMEOUT_SECONDS, connect=OLLAMA_CONNECT_TIMEOUT_SECONDS), limits=httpx.Limits(max_keepalive_connections=20, max_connections=50))


@app.on_event("shutdown")
async def shutdown():
    global client
    if client is not None:
        await client.aclose()


async def _fetch_ollama_tags() -> dict:
    global client
    assert client is not None
    response = await client.get(f"{OLLAMA_URL}/api/tags")
    response.raise_for_status()
    return response.json()


@app.get("/health")
async def health():
    global client
    if client is None:
        return JSONResponse({"ok": False, "backend": "starting", "ollama": "unknown", "model": OLLAMA_MODEL, "prompt_model": OLLAMA_PROMPT_MODEL}, status_code=503)

    try:
        tags = await _fetch_ollama_tags()
        models = [item.get("name") for item in (tags.get("models") or []) if isinstance(item, dict) and item.get("name")]
        model_ready = OLLAMA_MODEL in models
        prompt_model_ready = OLLAMA_PROMPT_MODEL in models
        ok = model_ready and prompt_model_ready
        return JSONResponse({"ok": ok, "backend": "online", "ollama": "online", "model": OLLAMA_MODEL, "prompt_model": OLLAMA_PROMPT_MODEL, "model_ready": model_ready, "prompt_model_ready": prompt_model_ready, "installed_models": models}, status_code=200 if ok else 503)
    except Exception as e:
        return JSONResponse({"ok": False, "backend": "online", "ollama": "offline", "model": OLLAMA_MODEL, "prompt_model": OLLAMA_PROMPT_MODEL, "error": str(e)}, status_code=503)


@app.post("/chat")
async def chat(payload: ChatIn):
    print("HIT /chat:", payload.message)
    t0 = time.perf_counter()

    async def token_stream():
        global client
        assert client is not None
        req_json = {"model": OLLAMA_MODEL, "prompt": payload.message, "stream": True, "options": {"num_predict": 256, "temperature": 0.7, "top_p": 0.9}}
        try:
            async with client.stream("POST", f"{OLLAMA_URL}/api/generate", json=req_json) as r:
                r.raise_for_status()
                first = True
                async for line in r.aiter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if first and data.get("response"):
                        first = False
                        ttfb_ms = (time.perf_counter() - t0) * 1000
                        print(f"TTFB: {ttfb_ms:.0f}ms")
                    chunk = data.get("response")
                    if chunk:
                        yield chunk
        except Exception as e:
            print("chat stream error:", str(e))
            yield f"\n[stream error] {str(e)}"

    return StreamingResponse(token_stream(), media_type="text/plain")


@app.post("/prompt_stream")
async def prompt_stream(payload: ChatIn):
    print("HIT /prompt_stream:", payload.message)
    t0 = time.perf_counter()

    async def token_stream():
        global client
        assert client is not None
        system_prompt = _build_prompt_refiner_system_prompt()
        req_json = {"model": OLLAMA_PROMPT_MODEL, "prompt": f"{system_prompt}\n\nUser idea:\n{payload.message.strip()}", "stream": True, "options": {"num_predict": 420, "temperature": 0.25, "top_p": 0.9}}
        emitted_any = False
        try:
            async with client.stream("POST", f"{OLLAMA_URL}/api/generate", json=req_json) as r:
                r.raise_for_status()
                first = True
                async for line in r.aiter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if first and data.get("response"):
                        first = False
                        ttfb_ms = (time.perf_counter() - t0) * 1000
                        print(f"Prompt TTFB: {ttfb_ms:.0f}ms")
                    chunk = data.get("response")
                    if chunk:
                        emitted_any = True
                        yield chunk
            if not emitted_any:
                yield _build_local_prompt_fallback(payload.message)
        except Exception as e:
            print("prompt_stream error:", str(e))
            yield _build_local_prompt_fallback(payload.message)

    return StreamingResponse(token_stream(), media_type="text/plain")


@app.post("/orch")
async def orch(payload: ChatIn):
    global client
    assert client is not None
    print("HIT /orch:", payload.message)
    try:
        return JSONResponse(await run_orchestrator(client, payload.message))
    except Exception as e:
        print("Orchestrator error:", str(e))
        return JSONResponse({"mode": "error", "error": str(e)}, status_code=500)


@app.post("/orch_stream")
async def orch_stream(payload: ChatIn):
    global client
    assert client is not None
    print("HIT /orch_stream:", payload.message)

    async def stream():
        try:
            async for line in run_orchestrator_stream(client, payload.message):
                yield line
        except httpx.ReadTimeout as e:
            print("orch_stream timeout:", str(e))
            yield _ndjson_event("error", {
                "agent": "planner",
                "task_id": "PLAN0",
                "stage": "orch_stream",
                "error": "The orchestrator stream timed out while waiting for the model.",
                "detail": str(e),
            })
            yield _ndjson_event("done", {"status": "error", "reason": "timeout"})
        except httpx.RequestError as e:
            print("orch_stream request error:", str(e))
            yield _ndjson_event("error", {
                "agent": "planner",
                "task_id": "PLAN0",
                "stage": "orch_stream",
                "error": "The orchestrator stream could not reach the model service.",
                "detail": str(e),
            })
            yield _ndjson_event("done", {"status": "error", "reason": "request_error"})
        except Exception as e:
            print("orch_stream error:", str(e))
            yield _ndjson_event("error", {
                "agent": "planner",
                "task_id": "PLAN0",
                "stage": "orch_stream",
                "error": str(e) or "The orchestrator stream failed.",
                "detail": str(e),
            })
            yield _ndjson_event("done", {"status": "error", "reason": "exception"})

    return StreamingResponse(
        stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/agent_check")
async def agent_check():
    global client
    assert client is not None
    try:
        return JSONResponse(await run_agent_self_test(client))
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


@app.post("/export_project")
async def export_project(payload: ChatIn):
    global client
    assert client is not None
    print("HIT /export_project:", payload.message)

    validation_feedback = None
    last_validation_report = None
    run_result = _load_run_result(payload.run_file)

    if run_result is not None:
        try:
            zip_path = build_project_zip_from_result(run_result)
            return _build_export_file_response(
                zip_path,
                mode="run-artifact",
                note="Export used the completed run artifact directly.",
            )
        except Exception as exc:
            validation_feedback = f"Existing run artifact could not be exported directly: {exc}"

    try:
        for attempt in range(1, EXPORT_MAX_ATTEMPTS + 1):
            raw, manifest = await _generate_export_manifest(client, payload.message, validation_feedback=validation_feedback, run_result=run_result)
            try:
                zip_path, validation_result = build_validated_zip_from_manifest(
                    manifest,
                    run_payload={
                        "prompt": payload.message,
                        "raw_model_output": raw,
                        "export_attempt": attempt,
                        "strict_validation": EXPORT_STRICT,
                        "export_mode": "model",
                        "run_file": payload.run_file,
                    },
                    strict=EXPORT_STRICT,
                )
                print("Export validation passed:", validation_result.to_json())
                return _build_export_file_response(zip_path, mode="model-strict")
            except ExportValidationError as e:
                last_validation_report = e.result.to_json()
                validation_feedback = e.result.to_text()
                print(f"Export attempt {attempt} failed validation\n{validation_feedback}")

                if EXPORT_STRICT and _is_runtime_only_validation_failure(last_validation_report):
                    zip_path, soft_validation = build_validated_zip_from_manifest(
                        manifest,
                        run_payload={
                            "prompt": payload.message,
                            "raw_model_output": raw,
                            "export_attempt": attempt,
                            "strict_validation": False,
                            "export_mode": "model_soft_validation",
                            "strict_failure": last_validation_report,
                            "run_file": payload.run_file,
                        },
                        strict=False,
                    )
                    print("Export recovered with structural validation only:", soft_validation.to_json())
                    return _build_export_file_response(
                        zip_path,
                        mode="model-soft",
                        note="Runtime install/build checks failed, so Phanes returned the structurally valid bundle instead.",
                    )

                if attempt >= EXPORT_MAX_ATTEMPTS:
                    print("Falling back to starter template export after model validation failures.")
                    return _build_template_export_response(
                        payload.message,
                        reason="model output could not pass export validation",
                        strict=False,
                    )
            except ValueError as e:
                validation_feedback = str(e)
                if attempt >= EXPORT_MAX_ATTEMPTS:
                    print("Falling back to starter template export after manifest parsing failure.")
                    return _build_template_export_response(
                        payload.message,
                        reason="model manifest parsing failed",
                        strict=False,
                    )

        return _build_template_export_response(
            payload.message,
            reason="export generation exhausted all attempts",
            strict=False,
        )
    except ValueError as e:
        print("Export project manifest/value error:", str(e))
        return _build_template_export_response(
            payload.message,
            reason=f"manifest generation error: {str(e)}",
            strict=False,
        )
    except httpx.HTTPStatusError as e:
        try:
            response_text = e.response.text
        except Exception:
            response_text = ""
        print("Export project HTTP error:", str(e))
        return _build_template_export_response(
            payload.message,
            reason=f"model request failed: {str(e) or response_text}",
            strict=False,
        )
    except httpx.RequestError as e:
        print("Export project request error:", str(e))
        return _build_template_export_response(
            payload.message,
            reason=f"model service unreachable: {str(e)}",
            strict=False,
        )
    except Exception as e:
        print("Export project error:", str(e))
        return JSONResponse(
            _build_export_error_payload(
                error=str(e),
                stage="exception",
                detail=str(e),
                validation=last_validation_report,
            ),
            status_code=500,
        )
