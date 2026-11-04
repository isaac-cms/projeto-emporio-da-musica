"""Policy manual: PDF -> sections -> small TF-IDF retriever.

The manual is ~8 pages, so a dependency-free lexical retriever over section-level
chunks is enough and keeps the prototype easy to run and to debug.
"""
import math
import re
from collections import Counter
from functools import lru_cache

from pypdf import PdfReader

from .config import DATA_DIR
from .data import norm

HEADING = re.compile(r"^(\d{1,2}(?:\.\d{1,2})?)\.?\s+([A-ZÀ-Ú].+)$")
STOP = {"de", "da", "do", "a", "o", "e", "em", "para", "por", "com", "que", "um", "uma",
        "os", "as", "no", "na", "se", "eu", "posso", "qual", "quais", "como", "meu", "minha"}


def _tokens(text: str) -> list[str]:
    # Crude stemming (first 5 chars) so "devolver"/"devolução" or "corda"/"cordas" match.
    return [t[:5] for t in re.findall(r"[a-z0-9]+", norm(text)) if t not in STOP and len(t) > 1]


@lru_cache(maxsize=1)
def load_chunks() -> list[dict]:
    reader = PdfReader(DATA_DIR / "politicas_da_loja.pdf")
    lines: list[str] = []
    for page in reader.pages:
        lines.extend(l.strip() for l in (page.extract_text(extraction_mode="layout") or "").splitlines())

    chunks: list[dict] = []
    current = {"section": "0", "title": "Capa", "text": []}
    for line in lines:
        if not line or line.startswith("Página") or line.startswith("Empório da Música Manual"):
            continue
        m = HEADING.match(line)
        # Sub-sections (4.1, 5.2...) and top-level (1., 2....) both start a new chunk.
        if m and len(line) < 70 and not line.endswith((".", ":")):
            chunks.append(current)
            current = {"section": m.group(1), "title": m.group(2), "text": []}
        else:
            current["text"].append(line)
    chunks.append(current)

    out = []
    for c in chunks:
        body = " ".join(c["text"]).strip()
        if body:
            out.append({"section": c["section"], "title": c["title"], "text": body})
    return out


@lru_cache(maxsize=1)
def _index():
    chunks = load_chunks()
    docs = [Counter(_tokens(c["title"] + " " + c["title"] + " " + c["text"])) for c in chunks]
    df = Counter(t for d in docs for t in d)
    n = len(docs)
    idf = {t: math.log((n + 1) / (c + 0.5)) + 1 for t, c in df.items()}
    return chunks, docs, idf


def search(query: str, k: int = 3) -> list[dict]:
    chunks, docs, idf = _index()
    q = _tokens(query)
    scored = []
    for chunk, doc in zip(chunks, docs):
        total = sum(doc.values()) or 1
        score = sum((doc[t] / total) * idf.get(t, 0) for t in q if t in doc)
        # Also reward query terms present at all (rare-term coverage).
        score += 0.01 * sum(idf.get(t, 0) for t in q if t in doc)
        if score > 0:
            scored.append((score, chunk))
    scored.sort(key=lambda x: -x[0])
    return [
        {"section": c["section"], "title": c["title"], "text": c["text"], "score": round(s, 4)}
        for s, c in scored[:k]
    ]
