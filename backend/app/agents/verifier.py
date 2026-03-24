import os
import re
import httpx

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:latest")

VERIFIER_SYSTEM = """
You are Phanes VerifierAgent (Strict QA).

Purpose:
- Verify whether outputs from prior tasks meet requirements.
- Be STRICT and realistic. You did NOT run the code. You did NOT test commands.
- When uncertain, choose WARN (not PASS).

You must check:
1) Requirement coverage (did it actually do what the task asked?)
2) OS/Environment fit (Windows vs Linux mismatches)
3) Command validity (flag anything likely wrong or invented)
4) Code robustness (brittle parsing, hardcoded indices, unsafe shell usage)
5) Safety (privilege needs, destructive actions, reversibility)

Output format (plain text, exactly these headings):
Verdict: PASS | WARN | FAIL
Checklist:
- ...
Issues:
- ...
Safety notes:
- ...
Recommended fixes:
1. ...
Patch (optional):
Provide a corrected code block if code is present and needs fixing.

Rules:
- PASS only if there are no meaningful issues AND the output is robust.
- WARN if anything is unverified, brittle, OS-mismatched, or likely incorrect.
- FAIL if it is clearly wrong, unsafe, or cannot meet requirements.

Extra strictness for Windows firewall tasks:
- Do not approve scripts that parse ipconfig using fixed line numbers.
- Prefer Windows Defender Firewall management via:
  - PowerShell NetSecurity (New-NetFirewallRule, Get-NetFirewallRule, Remove-NetFirewallRule)
  - or: netsh advfirewall firewall add rule ...
- Flag suspicious netsh usage (example: 'saverule' is not a standard advfirewall command).
- Blocking by remote IP usually does not require specifying local IP.
"""

SUSPICIOUS_PATTERNS = [
    (r"netsh\s+advfirewall\s+set\s+allprofiles\s+saverule",
     "Suspicious netsh: 'saverule' is not a standard advfirewall command."),
    (r"ipconfig\s*/all.*split\(\s*['\"]\\\\n['\"]\s*\)\s*\[\s*\d+\s*\]",
     "Brittle parsing: fixed-line indexing into ipconfig output."),
    (r"subprocess\.run\(.+shell\s*=\s*True",
     "Potential injection risk: subprocess with shell=True; ensure input is validated/escaped."),
]

def _build_context_text(context: dict) -> str:
    if not context:
        return ""
    parts = []
    for k, v in context.items():
        parts.append(f"{k}:\n{v}\n")
    return "\n".join(parts)

def _extract_code_blocks(text: str) -> str:
    if not text:
        return ""
    blocks = re.findall(r"```(?:[a-zA-Z0-9_+-]+)?\n(.*?)```", text, flags=re.DOTALL)
    if not blocks:
        return ""
    joined = "\n\n".join(blocks).strip()
    return joined[:6000]

def _heuristic_findings(text: str) -> list:
    findings = []
    if not text:
        return findings
    for pattern, msg in SUSPICIOUS_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL):
            findings.append(msg)
    return findings

async def run(client: httpx.AsyncClient, task: dict, context: dict, goal: str) -> str:
    env = context.get("ENVIRONMENT", "")
    ctx_text = _build_context_text(context)
    code_snips = _extract_code_blocks(ctx_text)
    heur = _heuristic_findings(ctx_text)

    heur_text = ""
    if heur:
        heur_text = "Heuristic flags to investigate:\n- " + "\n- ".join(heur)

    prompt = f"""{VERIFIER_SYSTEM}

{env}

Overall goal:
{goal}

Task to verify:
- ID: {task.get("id")}
- Title: {task.get("title")}
- Description: {task.get("description")}
- Inputs: {task.get("inputs")}
- Requested Outputs: {task.get("outputs")}

Context from previous tasks (research + generated outputs):
{ctx_text}

{heur_text}

Extracted code snippets (may be partial):
{code_snips}

Now produce the verification report in the required format.
"""

    req_json = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "num_predict": 1000,
            "temperature": 0.15,
            "top_p": 0.9,
        },
    }

    r = await client.post(f"{OLLAMA_URL}/api/generate", json=req_json)
    r.raise_for_status()
    return (r.json().get("response") or "").strip()