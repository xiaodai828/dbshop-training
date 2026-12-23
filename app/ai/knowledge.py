"""企业知识库与轻量 BM25 检索（RAG 检索层）。"""
import math
import re
from collections import Counter
from pathlib import Path

KB_DIR = Path(__file__).resolve().parent / "kb"

_chunks: list[dict] = []
_df: Counter = Counter()
_avgdl: float = 1.0
_ready = False


def tokenize(text: str) -> list[str]:
    text = (text or "").lower()
    tokens = re.findall(r"[a-z0-9_]{2,}", text)
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


def _parse_docs() -> list[dict]:
    docs = []
    if not KB_DIR.exists():
        return docs
    for path in sorted(KB_DIR.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, re.S)
        if not m:
            continue
        meta_raw, body = m.group(1), m.group(2).strip()
        meta = {}
        for line in meta_raw.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                meta[key.strip()] = value.strip()
        doc_id = meta.get("id", path.stem)
        doc_title = meta.get("title", path.stem)
        sections = re.split(r"\n##\s+", "\n" + body)
        index = 0
        for section in sections:
            section = section.strip()
            if not section:
                continue
            lines = section.splitlines()
            heading = lines[0].strip()
            content = " ".join(line.strip() for line in lines[1:] if line.strip())
            if not content:
                continue
            index += 1
            docs.append(
                {
                    "doc_id": doc_id,
                    "doc_title": doc_title,
                    "heading": heading,
                    "chunk_id": f"{doc_id}-{index:02d}",
                    "title": f"{doc_title} · {heading}",
                    "text": content,
                }
            )
    return docs


def _ensure_index() -> None:
    global _ready, _chunks, _df, _avgdl
    if _ready:
        return
    docs = _parse_docs()
    df: Counter = Counter()
    chunks = []
    total_len = 0
    for doc in docs:
        tokens = tokenize(doc["title"] + " " + doc["text"])
        tf = Counter(tokens)
        chunks.append({**doc, "tf": tf, "dl": len(tokens)})
        total_len += len(tokens)
        for token in tf:
            df[token] += 1
    _chunks = chunks
    _df = df
    _avgdl = total_len / max(1, len(chunks))
    _ready = True


def retrieve(query: str, top_k: int = 2) -> list[dict]:
    """BM25 检索，返回最相关的知识库片段。"""
    _ensure_index()
    if not _chunks:
        return []
    q_tokens = tokenize(query)
    if not q_tokens:
        q_tokens = tokenize("数据库 规范")
    n = len(_chunks)
    k1, b = 1.5, 0.75
    scored = []
    for chunk in _chunks:
        score = 0.0
        for token in set(q_tokens):
            tf = chunk["tf"].get(token, 0)
            if tf == 0:
                continue
            df = _df.get(token, 0)
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            denom = tf + k1 * (1 - b + b * chunk["dl"] / max(_avgdl, 0.001))
            score += idf * (tf * (k1 + 1)) / denom
        if score > 0:
            scored.append((score, chunk))
    scored.sort(key=lambda x: -x[0])
    results = []
    for score, chunk in scored[:top_k]:
        text = chunk["text"]
        snippet = text if len(text) <= 190 else text[:188].rstrip() + "…"
        results.append(
            {
                "id": chunk["chunk_id"],
                "doc_id": chunk["doc_id"],
                "title": chunk["title"],
                "snippet": snippet,
                "text": text,
                "score": round(score, 3),
            }
        )
    if not results:
        # 极端兜底：返回第一个片段，避免评审项没有引用
        chunk = _chunks[0]
        results.append(
            {
                "id": chunk["chunk_id"],
                "doc_id": chunk["doc_id"],
                "title": chunk["title"],
                "snippet": chunk["text"][:180],
                "text": chunk["text"],
                "score": 0.0,
            }
        )
    return results


def kb_stats() -> dict:
    _ensure_index()
    docs = {}
    for chunk in _chunks:
        docs.setdefault(chunk["doc_id"], chunk["doc_title"])
    return {
        "doc_count": len(docs),
        "chunk_count": len(_chunks),
        "docs": [{"id": k, "title": v} for k, v in docs.items()],
    }


def all_docs() -> list[dict]:
    _ensure_index()
    grouped: dict = {}
    for chunk in _chunks:
        doc = grouped.setdefault(
            chunk["doc_id"],
            {"id": chunk["doc_id"], "title": chunk["doc_title"], "sections": []},
        )
        doc["sections"].append(
            {"id": chunk["chunk_id"], "heading": chunk["heading"], "text": chunk["text"]}
        )
    return list(grouped.values())
