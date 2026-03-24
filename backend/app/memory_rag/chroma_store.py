from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
import os

import chromadb
from chromadb.config import Settings


@dataclass
class RagHit:
    id: str
    text: str
    metadata: Dict[str, Any]
    distance: float


class ChromaRagStore:
    """
    Local persistent ChromaDB store.
    Stores:
      - documents (text chunks)
      - embeddings
      - metadata (run file, agent, task_id, verdict, etc.)
    """

    def __init__(
        self,
        persist_dir: str = None,
        collection_name: str = "phanes_memory",
    ):
        if persist_dir is None:
            # backend/vectorstore by default
            persist_dir = os.path.join(os.getcwd(), "vectorstore")

        self.client = chromadb.PersistentClient(
            path=persist_dir,
            settings=Settings(anonymized_telemetry=False),
        )
        self.col = self.client.get_or_create_collection(name=collection_name)

    def reset(self):
        name = self.col.name
        self.client.delete_collection(name)
        self.col = self.client.get_or_create_collection(name=name)

    def upsert(
        self,
        ids: List[str],
        texts: List[str],
        embeddings: List[List[float]],
        metadatas: List[Dict[str, Any]],
    ):
        self.col.upsert(
            ids=ids,
            documents=texts,
            embeddings=embeddings,
            metadatas=metadatas,
        )

    def query(
        self,
        query_embedding: List[float],
        k: int = 5,
        where: Optional[Dict[str, Any]] = None,
    ) -> List[RagHit]:
        res = self.col.query(
            query_embeddings=[query_embedding],
            n_results=k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )

        hits: List[RagHit] = []
        ids = res.get("ids", [[]])[0]
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        dists = res.get("distances", [[]])[0]

        for i in range(len(ids)):
            hits.append(
                RagHit(
                    id=ids[i],
                    text=docs[i],
                    metadata=metas[i] or {},
                    distance=float(dists[i]) if dists else 0.0,
                )
            )
        return hits