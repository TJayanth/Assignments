"""Index the procedures and the public documents for retrieve_documents."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pypdf import PdfReader  # noqa: E402

from fetch_documents import SOURCES, fetch  # noqa: E402
from triage.retrieval import (COLLECTION, DEFAULT_INDEX, DOCUMENT_PREFIX,  # noqa: E402
                              embed, open_client)

PROCEDURES = ROOT / "data" / "documents" / "procedures"
PASSAGE_CHARS = 600
OVERLAP_CHARS = 100
BATCH = 32


def split_text(text, size=PASSAGE_CHARS, overlap=OVERLAP_CHARS):
    """Overlapping passages that break between words."""
    text = " ".join(text.split())
    parts, start = [], 0
    while start < len(text):
        end = start + size
        if end < len(text):
            space = text.rfind(" ", start, end)
            end = space if space > start else end
        parts.append(text[start:end].strip())
        if end >= len(text):
            break
        space = text.find(" ", end - overlap)
        start = space + 1 if start < space < end else end
    return parts


def procedure_passages(folder=PROCEDURES):
    for path in sorted(Path(folder).glob("*.md")):
        sections = re.split(r"^## \[([^\]]+)\]", path.read_text(encoding="utf-8"), flags=re.M)
        for section, body in zip(sections[1::2], sections[2::2]):
            yield {"id": f"procedure:{section}", "text": " ".join(body.split()),
                   "kind": "procedure", "section": section, "cite": f"doc:{section}",
                   "source": f"Synthetic procedure, {path.name}"}


def pdf_passages(source, path):
    reader = PdfReader(path)
    first, last = source["pages"]
    for page in range(first, last + 1):
        for i, text in enumerate(split_text(reader.pages[page - 1].extract_text() or "")):
            yield {"id": f"{source['id']}:{page}:{i}", "text": text,
                   "kind": "public", "section": "", "cite": f"doc:{source['id']}:p{page}",
                   "source": f"{source['publisher']} ({source['year']}), PDF page {page}"}


def all_passages():
    passages = list(procedure_passages())
    for source in json.loads(SOURCES.read_text(encoding="utf-8")):
        passages.extend(pdf_passages(source, fetch(source)))
    return passages


def build(passages, path=DEFAULT_INDEX, embedder=embed):
    client = open_client(path)
    if COLLECTION in [c.name for c in client.list_collections()]:
        client.delete_collection(COLLECTION)
    collection = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine"},
                                          embedding_function=None)
    for start in range(0, len(passages), BATCH):
        batch = passages[start:start + BATCH]
        collection.add(
            ids=[p["id"] for p in batch],
            documents=[p["text"] for p in batch],
            embeddings=embedder([DOCUMENT_PREFIX + p["text"] for p in batch]),
            metadatas=[{k: p[k] for k in ("kind", "section", "cite", "source")} for p in batch])
    return len(passages)


if __name__ == "__main__":
    print(f"indexed {build(all_passages())} passages in {DEFAULT_INDEX}")
