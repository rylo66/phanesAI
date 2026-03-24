import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import httpx

from .embedder_ollama import embed_texts
from .chroma_store import ChromaRagStore


def _safe_text(x: Any) -> str:
    if x is None:
        return ""
    if isinstance(x, str):
        return x
    return json.dumps(x, ensure_ascii=False)


def _extract_docs_from_run(run_path: Path, run_obj: Dict[str, Any]) -> List[Tuple[str, str, Dict[str, Any]]]:
    """
    Returns list of (doc_id, text, metadata) from one run file.
    We store each task output as a chunk.
    """
    docs: List[Tuple[str, str, Dict[str, Any]]] = []
    user_msg = _safe_text(run_obj.get("user_message", ""))

    results = run_obj.get("results", []) or []
    for idx, r in enumerate(results):
        task_id = _safe_text(r.get("task_id"))
        agent = _safe_text(r.get("agent"))
        status = _safe_text(r.get("status"))
        output = _safe_text(r.get("output"))

        # A compact chunk: include query + result, good for retrieval
        text = (
            f"USER_MESSAGE:\n{user_msg}\n\n"
            f"TASK:\n{task_id} ({agent}) status={status}\n\n"
            f"OUTPUT:\n{output}\n"
        ).strip()

        doc_id = f"{run_path.stem}__{idx}__{task_id}__{agent}"
        meta = {
            "run_file": str(run_path.name),
            "task_id": task_id,
            "agent": agent,
            "status": status,
        }
        docs.append((doc_id, text, meta))

    return docs


async def index_all_runs(
    runs_dir: Path,
    store: ChromaRagStore,
    client: httpx.AsyncClient,
    reset: bool = False,
) -> None:
    if reset:
        store.reset()

    run_files = sorted(runs_dir.glob("*.json"))
    print(f"[RAG] Found {len(run_files)} run files in {runs_dir}")

    batch_ids: List[str] = []
    batch_texts: List[str] = []
    batch_metas: List[Dict[str, Any]] = []

    for rf in run_files:
        try:
            obj = json.loads(rf.read_text(encoding="utf-8"))
        except Exception:
            # fallback for weird encoding
            obj = json.loads(rf.read_text())

        docs = _extract_docs_from_run(rf, obj)
        for doc_id, text, meta in docs:
            batch_ids.append(doc_id)
            batch_texts.append(text)
            batch_metas.append(meta)

    if not batch_ids:
        print("[RAG] No documents extracted. Nothing to index.")
        return

    print(f"[RAG] Embedding {len(batch_texts)} chunks...")
    embeddings = await embed_texts(client, batch_texts)

    print("[RAG] Upserting into Chroma...")
    store.upsert(batch_ids, batch_texts, embeddings, batch_metas)
    print("[RAG] Done indexing.")


async def main() -> None:
    # File is: backend/app/memory_rag/index_runs.py
    # parents[0]=memory_rag, [1]=app, [2]=backend, [3]=phanes (too high)
    backend_dir = Path(__file__).resolve().parents[2]
    runs_dir = backend_dir / "runs"
    persist_dir = backend_dir / "vectorstore"

    print(f"[RAG] Using backend dir: {backend_dir}")
    print(f"[RAG] Looking for runs in: {runs_dir}")
    print(f"[RAG] Vectorstore will persist to: {persist_dir}")

    # Ensure persist dir exists (Chroma can create it, but this avoids confusion)
    persist_dir.mkdir(parents=True, exist_ok=True)

    store = ChromaRagStore(
    persist_dir=str(persist_dir),
    collection_name="phanes_runs",
)

    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
        await index_all_runs(runs_dir, store, client, reset=True)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())