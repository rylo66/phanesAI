import asyncio
from typing import List, Optional

import httpx


DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_MODEL = "nomic-embed-text"


def _truncate(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return text
    return text if len(text) <= max_chars else text[:max_chars]


async def embed_texts(
    client: httpx.AsyncClient,
    texts: List[str],
    model: str = DEFAULT_MODEL,
    batch_size: int = 4,
    retries: int = 6,
    per_item_max_chars: int = 8000,
    ollama_url: str = DEFAULT_OLLAMA_URL,
) -> List[List[float]]:
    """
    Returns embeddings for a list of texts using Ollama /api/embed.

    - batches requests (batch_size)
    - retries with exponential backoff
    - truncates very large texts (per_item_max_chars) to prevent huge payload/timeouts
    """
    if not texts:
        return []

    safe_texts = [_truncate(t or "", per_item_max_chars) for t in texts]
    out: List[List[float]] = []

    total_batches = (len(safe_texts) + batch_size - 1) // batch_size
    for b in range(total_batches):
        start = b * batch_size
        batch = safe_texts[start : start + batch_size]

        print(f"[RAG] Embedding batch {b+1}/{total_batches} (items {start+1}-{start+len(batch)})...")

        emb = await _embed_batch(
            client,
            batch,
            model=model,
            retries=retries,
            ollama_url=ollama_url,
        )
        out.extend(emb)

    return out


async def _embed_batch(
    client: httpx.AsyncClient,
    batch: List[str],
    model: str,
    retries: int,
    ollama_url: str,
) -> List[List[float]]:
    """
    Calls Ollama /api/embed for a batch and returns embeddings.
    Retries on network/timeouts/5xx with exponential backoff.
    """
    last_err: Optional[str] = None
    url = f"{ollama_url.rstrip('/')}/api/embed"

    payload = {
        "model": model,
        "input": batch,
    }

    for attempt in range(1, retries + 1):
        try:
            # IMPORTANT: embed can be slow. Do NOT use tiny timeouts.
            # We'll override per-request timeout even if client has a default.
            resp = await client.post(url, json=payload, timeout=httpx.Timeout(300.0, connect=10.0))
            # If Ollama returns an error, show body to understand why.
            if resp.status_code >= 400:
                body_preview = resp.text[:1000].replace("\n", " ")
                raise RuntimeError(f"HTTP {resp.status_code} from Ollama: {body_preview}")

            data = resp.json()

            # Ollama embed returns: {"model":"...","embeddings":[[...],[...]]}
            embeddings = data.get("embeddings")
            if not isinstance(embeddings, list):
                raise RuntimeError(f"Unexpected response shape from Ollama: {str(data)[:1000]}")

            if len(embeddings) != len(batch):
                raise RuntimeError(
                    f"Embedding count mismatch. Sent {len(batch)} texts, got {len(embeddings)} embeddings."
                )

            return embeddings

        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            print(f"[RAG] Embed attempt {attempt}/{retries} failed: {last_err}")

            # Backoff: 1s, 2s, 4s, 8s... (cap at 15s)
            if attempt < retries:
                sleep_s = min(15, 2 ** (attempt - 1))
                await asyncio.sleep(sleep_s)

    raise RuntimeError(f"Failed to get embeddings from Ollama after {retries} retries. Last error: {last_err}")