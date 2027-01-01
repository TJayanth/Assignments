"""Search over the indexed procedures and public documents. See docs/TOOLS.md."""
import json
import re
import urllib.request
from pathlib import Path

import chromadb
from chromadb.config import Settings

from triage.config import SETTINGS
from triage.tools import failure

DEFAULT_INDEX = Path(__file__).resolve().parents[2] / "generated" / "chroma"
COLLECTION = "documents"
EMBED_URL = SETTINGS["ollama_url"] + "/api/embed"
EMBED_MODEL = SETTINGS["embed_model"]
DOCUMENT_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "
# How many passages of each kind are returned, so the many public ones cannot crowd out procedures.
LIMITS = {"procedure": 2, "public": 3}
# Cosine similarity below which a passage does not count; chosen from test questions (docs/TOOLS.md).
MIN_SCORES = {"procedure": 0.62, "public": 0.68}
DISPLAY_CODE = re.compile(r"\bE[- ]?(\d{2})\b", re.IGNORECASE)
NO_MATCH = "No passage supports this. Do not cite a document for it."


def embed(texts):
    body = json.dumps({"model": EMBED_MODEL, "input": texts, "truncate": False}).encode()
    request = urllib.request.Request(EMBED_URL, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)["embeddings"]


def open_client(path):
    return chromadb.PersistentClient(str(path), settings=Settings(anonymized_telemetry=False))


def passage(text, meta, score=None):
    result = {"cite": meta["cite"], "source": meta["source"], "text": text}
    if score is not None:
        result["score"] = round(score, 3)
    return result


class DocumentIndex:
    def __init__(self, path=DEFAULT_INDEX, embedder=embed, min_scores=MIN_SCORES):
        self.path = Path(path)
        self.embedder = embedder
        self.min_scores = min_scores

    def retrieve_documents(self, query: str) -> dict:
        try:
            if not self.path.is_dir():
                return failure("unavailable", "retrieve_documents: the index has not been built")
            collection = open_client(self.path).get_collection(COLLECTION, embedding_function=None)
            codes = [f"E-{number}" for number in DISPLAY_CODE.findall(query)]
            # Embeddings barely tell codes apart, so a code is matched exactly or not at all.
            passages = (self._by_code(collection, codes) if codes
                        else self._by_meaning(collection, query))
        except (OSError, ValueError, chromadb.errors.ChromaError):
            return failure("unavailable", "retrieve_documents: the documents could not be searched")
        result = {"ok": True, "query": query, "passages": passages}
        if not passages:
            result["message"] = NO_MATCH
        return result

    def _by_code(self, collection, codes):
        found = collection.get(where={"section": {"$in": codes}})
        return [passage(text, meta)
                for text, meta in zip(found["documents"], found["metadatas"])]

    def _by_meaning(self, collection, query):
        vector = self.embedder([QUERY_PREFIX + query])
        passages = []
        for kind, limit in LIMITS.items():
            found = collection.query(query_embeddings=vector, n_results=limit,
                                     where={"kind": kind})
            for text, meta, distance in zip(found["documents"][0], found["metadatas"][0],
                                            found["distances"][0]):
                if 1 - distance >= self.min_scores[kind]:
                    passages.append(passage(text, meta, 1 - distance))
        return passages
