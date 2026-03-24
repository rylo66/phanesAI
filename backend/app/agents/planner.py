import os
import json
import httpx

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:latest")


PLANNER_SYSTEM = """You are Phanes PlannerAgent.
Your job: convert the user's request into a small set of tasks that specialist sub-agents can complete.

Return ONLY valid JSON in this exact schema:

{
  "goal": "string",
  "assumptions": ["string", "..."],
  "tasks": [
    {
      "id": "T1",
      "agent": "researcher|generator|verifier",
      "title": "short title",
      "description": "1-3 sentences",
      "inputs": ["string", "..."],
      "outputs": ["string", "..."]
    }
  ]
}

Rules:
- Keep tasks to 3–6 items.
- If the user wants code, include a verifier task.
- If the user asks for something risky/ambiguous, include an assumptions list.
- Do not include any extra commentary, markdown, or text outside the JSON.
"""


async def plan(client: httpx.AsyncClient, user_message: str) -> dict:
    prompt = f"{PLANNER_SYSTEM}\n\nUser request:\n{user_message}\n"

    req_json = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "num_predict": 512,
            "temperature": 0.2,
            "top_p": 0.9,
        },
    }

    r = await client.post(f"{OLLAMA_URL}/api/generate", json=req_json)
    r.raise_for_status()
    data = r.json()
    text = (data.get("response") or "").strip()

    # Try to parse JSON even if the model adds stray whitespace
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Fallback: attempt to extract JSON block
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise