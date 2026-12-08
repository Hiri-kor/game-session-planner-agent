"""TFT 지식 색인 (F3022) — 공식 패치 노트와 위키백과를 Chroma에 색인하고 검색한다.

명세의 '2회차 Vector DB' 자리에 들어가는 색인이다. 임베딩은 GMS(OpenAI 호환 /embeddings)로 만든다.
색인 만들기 (프로젝트 루트에서):  .venv/Scripts/python scripts/build_index.py --set 18
"""
import html
import json
import math
import os
import re

import requests

from . import settings
from .tools.config import DATA_DIR

INDEX_DIR = DATA_DIR / "chroma"
COLLECTION = "tft_knowledge"
UA = {"User-Agent": "Mozilla/5.0 (TFT planner educational project)"}
PATCH_BASE = "https://teamfighttactics.leagueoflegends.com"


class NoIndex(Exception):
    """색인이 아직 없음"""


def _client():
    import chromadb
    from chromadb.config import Settings
    return chromadb.PersistentClient(path=str(INDEX_DIR), settings=Settings(anonymized_telemetry=False))


def embed(texts: list[str]) -> list[list[float]]:
    base = (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    out = []
    for i in range(0, len(texts), 64):
        res = requests.post(f"{base}/embeddings", timeout=60,
                            headers={"Authorization": f"Bearer {os.getenv('OPENAI_API_KEY', '')}"},
                            json={"model": settings.EMBED_MODEL, "input": texts[i:i + 64]})
        res.raise_for_status()
        out += [d["embedding"] for d in sorted(res.json()["data"], key=lambda d: d["index"])]
    return out


STOPWORDS = {"어떻게", "바뀌었어", "바뀌었나", "바뀐", "변경", "뭐야", "무엇", "알려줘", "알려", "어떤", "방식이야",
             "방식", "이번", "패치", "패치에서", "있어", "효과가", "효과", "설명해줘", "대해", "뭔가요", "얼마나"}
PARTICLES = ("으로", "에서", "에게", "까지", "부터", "은", "는", "이", "가", "을", "를", "에", "의", "도", "로", "랑", "와", "과")


def keywords(query: str) -> list[str]:
    """질문의 핵심 단어 — 조사를 떼고 흔한 질문어는 뺀다."""
    out = []
    for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", query):
        for p in PARTICLES:
            if w.endswith(p) and len(w) - len(p) >= 2:
                w = w[: -len(p)]
                break
        if w not in STOPWORDS and w not in out:
            out.append(w)
    return out


def _version(title: str) -> float:
    m = re.search(r"(\d+)\.(\d+) 패치", title)
    return int(m.group(1)) * 100 + int(m.group(2)) if m else 0


def search(query: str, k: int = settings.RAG_TOP_K) -> list[dict]:
    """하이브리드 검색: ① 핵심 단어가 든 조각(많이 든 순, 최신 패치 우선) ② 의미 유사도로 나머지를 채운다.
    패치 노트 조각은 수치 목록이 많아 의미 유사도만으로는 고유 명사 질문을 놓치기 때문이다."""
    if not INDEX_DIR.exists():
        raise NoIndex()
    try:
        col = _client().get_collection(COLLECTION)
    except Exception:
        raise NoIndex()
    if col.count() == 0:
        raise NoIndex()

    total = col.count()
    common_limit = max(5, int(total * 0.08))     # 조각의 8% 넘게 나오는 단어는 변별력이 없어 키워드 검색에서 뺀다
    hits: dict[str, dict] = {}
    for kw in keywords(query):
        got = col.get(where_document={"$contains": kw}, include=["documents", "metadatas"])
        df = len(got["ids"])
        if df == 0 or df > common_limit:
            continue
        weight = math.log(total / df)            # 드문 단어일수록 무겁게
        for cid, doc, m in zip(got["ids"], got["documents"], got["metadatas"]):
            h = hits.setdefault(cid, {"doc": doc, "meta": m, "kw": set(), "score": 0.0})
            h["kw"].add(kw)
            h["score"] += weight
    ranked = sorted(hits.items(), key=lambda x: (-x[1]["score"], -_version(x[1]["meta"]["title"])))
    out = [{"title": h["meta"]["title"], "url": h["meta"]["url"], "source": h["meta"]["source"],
            "snippet": h["doc"][:700], "match": "keyword", "keywords": sorted(h["kw"])}
           for _, h in ranked[:k]]

    if len(out) < k:
        res = col.query(query_embeddings=embed([query]), n_results=min(k * 2, col.count()))
        seen = {cid for cid, _ in ranked[:k]}
        for cid, doc, m, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]):
            if cid in seen or len(out) >= k:
                continue
            out.append({"title": m["title"], "url": m["url"], "source": m["source"], "snippet": doc[:700],
                        "match": "semantic", "distance": round(dist, 4)})
    return out


# ── 색인 만들기 ───────────────────────────────────────────────
def _html_to_text(raw: str) -> str:
    raw = re.sub(r"<(br|/p|/li|/h\d|/div|/tr)[^>]*>", "\n", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


def fetch_patch_notes(set_number: int) -> list[dict]:
    """해당 세트의 공식 패치 노트 (ko-kr). robots.txt: Allow /"""
    listing = requests.get(f"{PATCH_BASE}/ko-kr/news/game-updates/", headers=UA, timeout=20).text
    slugs = sorted(set(re.findall(rf"/ko-kr/news/game-updates/(teamfight-tactics-patch-{set_number}-\d+)[/\"]",
                                  listing)), key=lambda s: int(s.rsplit("-", 1)[1]))
    docs = []
    for slug in slugs:
        url = f"{PATCH_BASE}/ko-kr/news/game-updates/{slug}/"
        page = requests.get(url, headers=UA, timeout=20)
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page.text, re.S)
        if page.status_code != 200 or not m:
            continue
        blocks = []

        def walk(o):
            if isinstance(o, dict):
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
            elif isinstance(o, str) and len(o) > 300 and "<" in o:
                blocks.append(o)
        walk(json.loads(m.group(1)))
        if blocks:
            version = slug.rsplit("-", 2)
            docs.append({"title": f"전략적 팀 전투 {version[-2]}.{version[-1]} 패치 노트", "url": url,
                         "source": "Riot Games 공식 패치 노트", "text": _html_to_text("\n".join(blocks))})
    return docs


def fetch_wikipedia(title: str = "전략적 팀 전투") -> list[dict]:
    res = requests.get("https://ko.wikipedia.org/w/api.php", headers=UA, timeout=20, params={
        "action": "query", "prop": "extracts", "explaintext": 1, "titles": title, "format": "json"}).json()
    page = next(iter(res["query"]["pages"].values()))
    if not page.get("extract"):
        return []
    return [{"title": f"위키백과: {page['title']}", "url": f"https://ko.wikipedia.org/wiki/{page['title'].replace(' ', '_')}",
             "source": "위키백과 (CC BY-SA 4.0)", "text": page["extract"]}]


def build(docs: list[dict]) -> int:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    splitter = RecursiveCharacterTextSplitter(chunk_size=700, chunk_overlap=100,
                                              separators=["\n\n", "\n", ". ", " "])
    chunks, metas, ids = [], [], []
    for d in docs:
        for i, c in enumerate(splitter.split_text(d["text"])):
            chunks.append(f"[{d['title']}]\n{c}")
            metas.append({"title": d["title"], "url": d["url"], "source": d["source"]})
            ids.append(f"{d['url']}#{i}")
    client = _client()
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    col = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})
    vectors = embed(chunks)
    for i in range(0, len(chunks), 200):
        col.add(ids=ids[i:i + 200], documents=chunks[i:i + 200], metadatas=metas[i:i + 200],
                embeddings=vectors[i:i + 200])
    return len(chunks)
