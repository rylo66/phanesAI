import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import httpx

from .chroma_store import ChromaRagStore
from .chunker import chunk_text
from .embedder_ollama import embed_texts


SUPPORTED_EXTENSIONS = {".txt", ".md", ".json", ".csv"}


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _guess_category(file_path: Path, knowledge_root: Path) -> str:
    """
    Example:
      backend/knowledge/raw/datasets/file.json -> datasets
      backend/knowledge/raw/docs/file.md -> docs
    """
    try:
        rel = file_path.relative_to(knowledge_root)
        parts = rel.parts
        if parts:
            return parts[0]
    except Exception:
        pass
    return "uncategorized"


def _read_txt_or_md(file_path: Path) -> str:
    return file_path.read_text(encoding="utf-8", errors="ignore")


def _read_json(file_path: Path) -> str:
    raw = file_path.read_text(encoding="utf-8", errors="ignore")
    data = json.loads(raw)

    if isinstance(data, list):
        rows = []
        for item in data:
            rows.append(json.dumps(item, ensure_ascii=False))
        return "\n".join(rows)

    return json.dumps(data, ensure_ascii=False, indent=2)


def _read_csv(file_path: Path) -> str:
    rows: List[str] = []
    with file_path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(json.dumps(row, ensure_ascii=False))
    return "\n".join(rows)


def read_file_to_text(file_path: Path) -> str:
    suffix = file_path.suffix.lower()

    if suffix == ".txt" or suffix == ".md":
        return _read_txt_or_md(file_path)

    if suffix == ".json":
        return _read_json(file_path)

    if suffix == ".csv":
        return _read_csv(file_path)

    return ""


def extract_knowledge_docs(
    file_path: Path,
    knowledge_root: Path,
) -> List[Tuple[str, str, Dict[str, Any]]]:
    """
    Returns list of (doc_id, text, metadata) for one knowledge file.
    """
    text = read_file_to_text(file_path)
    if not text.strip():
        return []

    chunks = chunk_text(text)
    if not chunks:
        return []

    category = _guess_category(file_path, knowledge_root)
    content_type = file_path.suffix.lower().lstrip(".")

    docs: List[Tuple[str, str, Dict[str, Any]]] = []

    for idx, chunk in enumerate(chunks):
        doc_id = f"knowledge__{file_path.stem}__{idx}"
        meta = {
            "source_type": "knowledge",
            "file_name": file_path.name,
            "file_path": str(file_path),
            "category": category,
            "content_type": content_type,
            "chunk_index": idx,
        }
        docs.append((doc_id, chunk, meta))

    return docs


async def index_all_knowledge(
    knowledge_dir: Path,
    store: ChromaRagStore,
    client: httpx.AsyncClient,
    reset: bool = False,
) -> None:
    if reset:
        store.reset()

    file_paths: List[Path] = []
    for ext in SUPPORTED_EXTENSIONS:
        file_paths.extend(knowledge_dir.rglob(f"*{ext}"))

    file_paths = sorted(file_paths)

    print(f"[RAG] Found {len(file_paths)} knowledge files in {knowledge_dir}")

    batch_ids: List[str] = []
    batch_texts: List[str] = []
    batch_metas: List[Dict[str, Any]] = []

    for file_path in file_paths:
        try:
            docs = extract_knowledge_docs(file_path, knowledge_dir)
            for doc_id, text, meta in docs:
                batch_ids.append(doc_id)
                batch_texts.append(text)
                batch_metas.append(meta)
        except Exception as e:
            print(f"[RAG] Skipping {file_path.name}: {e}")

    if not batch_ids:
        print("[RAG] No knowledge documents extracted. Nothing to index.")
        return

    print(f"[RAG] Embedding {len(batch_texts)} knowledge chunks...")
    embeddings = await embed_texts(client, batch_texts)

    print("[RAG] Upserting knowledge into Chroma...")
    store.upsert(batch_ids, batch_texts, embeddings, batch_metas)
    print("[RAG] Done indexing knowledge.")


async def main() -> None:
    # backend/app/memory_rag/index_knowledge.py -> parents[2] == backend/
    backend_dir = Path(__file__).resolve().parents[2]
    knowledge_dir = backend_dir / "knowledge" / "raw"
    persist_dir = backend_dir / "vectorstore"

    print(f"[RAG] Using backend dir: {backend_dir}")
    print(f"[RAG] Looking for knowledge in: {knowledge_dir}")
    print(f"[RAG] Vectorstore will persist to: {persist_dir}")

    knowledge_dir.mkdir(parents=True, exist_ok=True)
    persist_dir.mkdir(parents=True, exist_ok=True)

    store = ChromaRagStore(
        persist_dir=str(persist_dir),
        collection_name="phanes_knowledge",
    )

    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
        await index_all_knowledge(knowledge_dir, store, client, reset=True)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())