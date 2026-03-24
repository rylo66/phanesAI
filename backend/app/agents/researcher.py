import os
from pathlib import Path
from typing import Any, Dict, List

import httpx
import chromadb
from chromadb.config import Settings

from app.memory_rag.embedder_ollama import embed_texts


OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:latest")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "qwen3-embedding")

KNOWLEDGE_COLLECTION = os.getenv("PHANES_KNOWLEDGE_COLLECTION", "phanes_knowledge")
RESEARCH_TOP_K = int(os.getenv("PHANES_RESEARCH_TOP_K", "3"))


RESEARCHER_SYSTEM = """You are Phanes ResearchAgent.

Your job: gather key technical facts, constraints, and best practices needed to complete a task.

Output format (plain text with headings):
- Summary (2-5 bullets)
- Key facts (bullets)
- Risks & constraints (bullets)
- Recommended approach (numbered steps)

Rules:
- Be specific and practical.
- Respect the ENVIRONMENT context.
- Use retrieved project knowledge when relevant.
- Do NOT write final implementation code unless the task explicitly asks for code.
"""


def _backend_dir() -> Path:
    return Path(__file__).resolve().parents[2]


def _format_knowledge_hits(hits: List[Dict[str, Any]], max_chars: int = 3000) -> str:
    if not hits:
        return ""

    blocks: List[str] = []

    for hit in hits:
        text = (hit.get("text") or "").strip()
        meta = hit.get("meta") or {}

        file_name = meta.get("file_name", "")
        category = meta.get("category", "")

        header = "Knowledge Context:"
        if file_name or category:
            header += f"\n- File: {file_name} | Category: {category}"

        blocks.append(f"{header}\n{text}".strip())

    combined = "\n\n".join(blocks).strip()
    return combined[:max_chars]


async def _knowledge_search(client: httpx.AsyncClient, query: str, k: int = 3) -> List[Dict[str, Any]]:
    backend_dir = _backend_dir()
    vectorstore_dir = backend_dir / "vectorstore"

    if not vectorstore_dir.exists():
        return []

    embeddings = await embed_texts(client, [query], model=OLLAMA_EMBED_MODEL)
    if not embeddings or not embeddings[0]:
        return []

    q_emb = embeddings[0]

    try:
        chroma_client = chromadb.PersistentClient(
            path=str(vectorstore_dir),
            settings=Settings(anonymized_telemetry=False),
        )
        collection = chroma_client.get_collection(KNOWLEDGE_COLLECTION)

        res = collection.query(
            query_embeddings=[q_emb],
            n_results=max(1, k),
            include=["documents", "metadatas", "distances"],
        )

        docs = (res.get("documents") or [[]])[0] or []
        metas = (res.get("metadatas") or [[]])[0] or []
        dists = (res.get("distances") or [[]])[0] or []

        hits: List[Dict[str, Any]] = []
        for i in range(len(docs)):
            hits.append(
                {
                    "text": docs[i] if i < len(docs) else "",
                    "meta": metas[i] if i < len(metas) else {},
                    "distance": dists[i] if i < len(dists) else None,
                }
            )

        return hits

    except Exception:
        return []


async def run(client: httpx.AsyncClient, task: dict, context: dict, goal: str) -> str:
    env = context.get("ENVIRONMENT", "")
    title = task.get("title", "")
    desc = task.get("description", "")

    search_query = f"{goal}\n{title}\n{desc}".strip()
    hits = await _knowledge_search(client, search_query, k=RESEARCH_TOP_K)
    knowledge_context = _format_knowledge_hits(hits)

    retrieved_block = ""
    if knowledge_context:
        retrieved_block = f"""
Retrieved project knowledge:
{knowledge_context}
"""

    prompt = f"""{RESEARCHER_SYSTEM}

{env}

Overall goal:
{goal}

Task ID: {task.get("id")}
Title: {title}
Description: {desc}
Inputs: {task.get("inputs")}
Requested Outputs: {task.get("outputs")}

{retrieved_block}
"""

    req_json = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "num_predict": 900,
            "temperature": 0.2,
            "top_p": 0.9,
        },
    }

    r = await client.post(f"{OLLAMA_URL}/api/generate", json=req_json)
    r.raise_for_status()
    return (r.json().get("response") or "").strip()