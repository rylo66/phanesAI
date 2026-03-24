import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

import chromadb
from chromadb.config import Settings

from app.memory_rag.embedder_ollama import embed_texts


OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:latest")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "qwen3-embedding")

RAG_TOP_K = int(os.getenv("RAG_TOP_K", "3"))

RUNS_COLLECTION = os.getenv("PHANES_RUNS_COLLECTION", "phanes_runs")
KNOWLEDGE_COLLECTION = os.getenv("PHANES_KNOWLEDGE_COLLECTION", "phanes_knowledge")


GENERATOR_SYSTEM = """You are Phanes GeneratorAgent.

You produce the requested output for a single task. Follow the environment constraints.

Rules:
- If VERIFIER_FEEDBACK is provided, you MUST apply it and produce an improved solution.
- Use retrieved knowledge if provided.
- Use "Past Lessons" if provided. Prefer patterns that previously passed verification.
- Keep it aligned to the user's environment (Windows laptop, local Ollama) unless user explicitly asks otherwise.
- Provide runnable code when asked, plus minimal run instructions when helpful.
- Do not claim you executed anything.
"""


def _backend_dir() -> Path:
    return Path(__file__).resolve().parents[2]


def _build_context_blob(context: dict) -> str:
    if not context:
        return ""

    keys_priority = ["ENVIRONMENT", "USER_GOAL", "VERIFIER_FEEDBACK"]
    parts: List[str] = []

    for k in keys_priority:
        if k in context and context[k]:
            parts.append(f"{k}:\n{context[k]}\n")

    for k, v in context.items():
        if k in keys_priority:
            continue
        if not v:
            continue
        s = str(v)
        if len(s) > 6000:
            s = s[:6000] + "\n... (truncated)\n"
        parts.append(f"{k}:\n{s}\n")
        if sum(len(p) for p in parts) > 20000:
            parts.append("... (context truncated)\n")
            break

    return "\n".join(parts).strip()


def _format_rag_hits(hits: List[Dict[str, Any]], max_chars: int = 4000) -> str:
    if not hits:
        return ""

    blocks: List[str] = []

    for hit in hits:
        text = (hit.get("text") or "").strip()
        meta = hit.get("meta") or {}

        source_type = meta.get("source_type", "unknown")
        file_name = meta.get("file_name", "")
        category = meta.get("category", "")

        run_file = meta.get("run_file", "")
        task_id = meta.get("task_id", "")
        agent = meta.get("agent", "")
        status = meta.get("status", "")

        header_lines = ["Retrieved Context:"]
        header_lines.append(f"- Source type: {source_type}")

        if source_type == "knowledge":
            if file_name:
                header_lines.append(f"- File: {file_name}")
            if category:
                header_lines.append(f"- Category: {category}")
        else:
            if run_file or task_id or agent or status:
                header_lines.append(f"- Run source: {run_file} | {task_id} | {agent} | {status}")

        block = "\n".join(header_lines) + f"\n{text}"
        blocks.append(block.strip())

    combined = "\n\n".join(blocks).strip()
    return combined[:max_chars]


def _get_chroma_client(persist_dir: Path):
    return chromadb.PersistentClient(
        path=str(persist_dir),
        settings=Settings(anonymized_telemetry=False),
    )


async def _rag_search_multi(client: httpx.AsyncClient, query: str, k: int = 3) -> List[Dict[str, Any]]:
    """
    Query both run memory and external knowledge memory.
    Returns merged and distance-sorted hits.
    """
    backend_dir = _backend_dir()
    vectorstore_dir = backend_dir / "vectorstore"

    if not vectorstore_dir.exists():
        return []

    embeddings = await embed_texts(client, [query], model=OLLAMA_EMBED_MODEL)
    if not embeddings or not embeddings[0]:
        return []

    q_emb = embeddings[0]

    try:
        chroma_client = _get_chroma_client(vectorstore_dir)
        hits: List[Dict[str, Any]] = []

        for collection_name in [KNOWLEDGE_COLLECTION, RUNS_COLLECTION]:
            try:
                collection = chroma_client.get_collection(collection_name)
                res = collection.query(
                    query_embeddings=[q_emb],
                    n_results=max(1, k),
                    include=["documents", "metadatas", "distances"],
                )

                docs = (res.get("documents") or [[]])[0] or []
                metas = (res.get("metadatas") or [[]])[0] or []
                dists = (res.get("distances") or [[]])[0] or []

                for i in range(len(docs)):
                    hits.append(
                        {
                            "text": docs[i] if i < len(docs) else "",
                            "meta": metas[i] if i < len(metas) else {},
                            "distance": dists[i] if i < len(dists) else None,
                        }
                    )
            except Exception:
                continue

        hits.sort(
            key=lambda x: x["distance"] if isinstance(x.get("distance"), (int, float)) else 999999
        )
        return hits[:k]

    except Exception:
        return []


async def run(client: httpx.AsyncClient, task: dict, context: dict, goal: str) -> str:
    task_id = task.get("id", "")
    title = task.get("title", "")
    desc = task.get("description", "")
    inputs = task.get("inputs", [])
    outputs = task.get("outputs", [])

    ctx_blob = _build_context_blob(context)

    verifier_feedback = (context.get("VERIFIER_FEEDBACK") or "").strip()
    has_feedback = bool(verifier_feedback)

    mem_query = f"{goal}\n{title}\n{desc}".strip()

    hits = await _rag_search_multi(client, mem_query, k=RAG_TOP_K)
    retrieved_context = _format_rag_hits(hits)

    context_block = ""
    if retrieved_context:
        context_block = f"""
Retrieved knowledge and lessons:
{retrieved_context}

IMPORTANT:
- Use this retrieved context when it is relevant.
- Reuse strong patterns from previous successful runs.
- Use external knowledge files when they clearly help with the task.
"""

    feedback_block = ""
    if has_feedback:
        feedback_block = f"""
VERIFIER_FEEDBACK (must fix):
{verifier_feedback}

IMPORTANT:
- Apply the feedback.
- Output the corrected final answer (include corrected code if code is involved).
- Do NOT ignore the feedback.
"""

    prompt = f"""{GENERATOR_SYSTEM}

Overall goal:
{goal}

Task:
- ID: {task_id}
- Title: {title}
- Description: {desc}
- Inputs: {inputs}
- Expected outputs: {outputs}

Shared context:
{ctx_blob}

{context_block}

{feedback_block}

Now produce the best possible output for THIS task.
"""

    req_json = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.4 if has_feedback else 0.7,
            "top_p": 0.9,
        },
    }

    r = await client.post(f"{OLLAMA_URL}/api/generate", json=req_json)
    r.raise_for_status()
    return (r.json().get("response") or "").strip()