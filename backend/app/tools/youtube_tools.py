"""YouTube 외부 API 툴 — 보조 정보 검색 (F3004)

검색어는 모델이 만들지 않고 Tool 이 조합한다. 시즌 번호는 매치 데이터의 값을 받는다
(모델이 학습 시점 기준의 옛 시즌을 지어내지 않게).

공략 영상은 덱을 시너지가 아니라 핵심 유닛 이름으로 부른다 ("시비르덱", "람머스 아지르덱").
그래서 키워드는 [핵심 유닛, 시너지] 순으로 받고, 제목에 키워드가 하나라도 든 영상만 남긴다.
"""
import html
from datetime import datetime, timedelta, timezone

import requests

from . import base, cache
from .config import TIMEOUT, YOUTUBE_SEARCH, youtube_key

RECENT_DAYS = 60
FETCH_RESULTS = 10      # 검색 1회 비용(100 units)은 개수와 무관하다 — 거를 여유를 둔다
SHOW_RESULTS = 3


def _relevant(videos: list, keywords: list[str]) -> list:
    """YouTube 는 맞는 영상이 없어도 비슷한 영상을 돌려준다. 제목에 키워드가 든 것만 남긴다.
    '악의 여단'처럼 띄어 쓴 키워드도 제목의 띄어쓰기와 상관없이 찾는다."""
    tokens = [k.replace(" ", "").lower() for k in keywords]
    return [v for v in videos if any(t in v["title"].replace(" ", "").lower() for t in tokens)]


def _quota_or_key_error(res) -> dict:
    try:
        reason = res.json()["error"]["errors"][0]["reason"]
    except (ValueError, KeyError, IndexError, TypeError):
        reason = ""
    if reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"):
        return base.fail(base.RATE_LIMIT, "오늘의 YouTube 검색 할당량을 모두 썼습니다.")
    if reason in ("keyInvalid", "keyExpired", "forbidden", "accessNotConfigured") \
            or res.status_code in (401, 403):
        return base.fail(base.INVALID_KEY, "YouTube API 키가 없거나 사용할 수 없습니다. 키 설정을 확인해 주세요.")
    return base.fail(base.BAD_ARGUMENT, "YouTube가 검색 요청 형식을 받아들이지 않았습니다.")


def search_guide_videos(keywords: list, set_number: int) -> dict:
    if (not isinstance(keywords, list) or not 1 <= len(keywords) <= 3
            or not all(isinstance(k, str) and len(k.strip()) >= 2 for k in keywords)):
        return base.fail(base.BAD_ARGUMENT, "keywords는 두 글자 이상인 단어 1~3개의 목록이어야 합니다.")
    if isinstance(set_number, bool) or not isinstance(set_number, int) or set_number <= 0:
        return base.fail(base.BAD_ARGUMENT, "set_number는 양의 정수여야 합니다.")

    keywords = [k.strip() for k in keywords]
    label = " ".join(keywords)
    query = f"롤체 시즌{set_number} {label} 덱 공략"
    videos = cache.get_videos(query)
    cached = videos is not None
    if not cached:
        key = youtube_key()
        if not key:
            return base.fail(base.INVALID_KEY, "YouTube API 키가 설정되지 않았습니다. .env 의 YOUTUBE_API_KEY 를 확인해 주세요.")
        after = (datetime.now(timezone.utc) - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            res = requests.get(YOUTUBE_SEARCH, timeout=TIMEOUT, params={
                "part": "snippet", "q": query, "type": "video", "maxResults": FETCH_RESULTS,
                "regionCode": "KR", "relevanceLanguage": "ko", "publishedAfter": after,
                "key": key})
        except requests.RequestException:   # 원문에는 키가 든 URL 이 섞인다
            return base.fail(base.UPSTREAM_ERROR, "YouTube에 연결하지 못했습니다.")
        if res.status_code != 200:
            if res.status_code >= 500:
                return base.fail(base.UPSTREAM_ERROR, f"YouTube 서버 오류입니다. (HTTP {res.status_code})")
            return _quota_or_key_error(res)
        videos = [{
            "title": html.unescape(it["snippet"]["title"]),
            "channel": html.unescape(it["snippet"]["channelTitle"]),
            "url": f"https://www.youtube.com/watch?v={it['id']['videoId']}",
            "published_at": it["snippet"]["publishedAt"][:10],
        } for it in res.json().get("items", []) if it.get("id", {}).get("videoId")]
        cache.put_videos(query, videos)     # 거르기 전 결과를 저장한다 (거르는 규칙이 바뀌어도 재사용)

    matched = _relevant(videos, keywords)[:SHOW_RESULTS]
    if not matched:
        return base.fail(base.NO_DATA, f"'{label}'의 최근 {RECENT_DAYS}일 공략 영상을 찾지 못했습니다.",
                         searched=len(videos))
    return base.ok({"query": query, "videos": matched, "cached": cached})
