"""로컬 서버 API 툴 — TFT 지식 검색 RAG (F3022)

외부 API로 확인할 수 없는 정보(패치 변경 사항, 시스템 규칙 등)를 물었을 때 쓴다.
색인이 없으면 NO_INDEX — '아직 자료를 모으지 못했다'고 답하게 한다.
"""
import os

import requests

from . import base


def search_knowledge(query: str, k: int = 4) -> dict:
    if not isinstance(query, str) or len(query.strip()) < 2:
        return base.fail(base.BAD_ARGUMENT, "query는 두 글자 이상이어야 합니다.")
    if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= 8:
        return base.fail(base.BAD_ARGUMENT, "k는 1~8 사이의 정수여야 합니다.")
    if not os.getenv("OPENAI_API_KEY"):
        return base.fail(base.INVALID_KEY, "임베딩에 쓸 OPENAI_API_KEY(GMS 키)가 설정되지 않았습니다.")
    from .. import rag
    try:
        results = rag.search(query.strip(), k)
    except rag.NoIndex:
        return base.fail(base.NO_INDEX, "지식 색인이 아직 없습니다. scripts/build_index.py로 먼저 색인을 만들어 주세요.")
    except requests.RequestException:
        return base.fail(base.UPSTREAM_ERROR, "임베딩 서버에 연결하지 못했습니다.")
    if not results:
        return base.fail(base.NO_DATA, "관련 문서를 찾지 못했습니다.")
    return base.ok({"query": query.strip(), "results": results})
