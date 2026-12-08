"""대화 맥락 (F3010)

보관하는 것: 세션의 조건(Riot ID, 모드, 날짜·시간, 길이, 기준, 목표 티어), 직전 결과 요약(추천 · 제외 덱, 판수 계산, LP),
           저장 대기 중인 계획 초안, 최근 대화(사용자 메시지와 답변, 답변은 앞부분만).
보관하지 않는 것: Tool 원본 응답(매치 상세 등) — 요약만 남긴다. 매치 데이터는 Tool 캐시가 따로 관리한다.
서버 프로세스 메모리에 둔다 (서버를 다시 켜면 비워진다).
"""
from copy import deepcopy

COND_KEYS = ("riot_id", "partner_riot_id", "mode", "play_date", "start_time", "end_time", "duration_minutes",
             "partner_start_time", "partner_end_time", "max_avg_placement",
             "target_tier", "target_division", "preferred_trait", "match_count")
HISTORY_KEEP = 8

_sessions: dict[str, dict] = {}


def load(session_id: str) -> dict:
    return deepcopy(_sessions.get(session_id) or {"cond": {}, "last_summary": None, "last_result": None,
                                                  "draft_plan": None, "history": []})


def save(session_id: str, mem: dict) -> None:
    mem["history"] = mem.get("history", [])[-HISTORY_KEEP:]
    _sessions[session_id] = deepcopy(mem)


def merge(prev: dict, new: dict) -> tuple[dict, list[str]]:
    """새 요청에서 말한 조건만 갱신한다. 반환: (합친 조건, 바뀐 항목 이름)"""
    cond, changed = dict(prev), []
    for k in COND_KEYS:
        v = new.get(k)
        if v is not None and v != prev.get(k):
            cond[k] = v
            changed.append(k)
    return cond, changed


def compact_result(result: dict) -> dict:
    """후속 질문에 쓸 직전 결과 요약 — 덱 통계 · 사유 · 계산 값만 (원본 매치 데이터는 넣지 않는다)"""
    keep = ("mode", "basis", "games_used", "threshold", "recommended", "excluded_decks", "excluded_modes",
            "time", "lp", "replans", "reason")
    return {k: result.get(k) for k in keep if result.get(k) is not None}


def clear(session_id: str) -> None:
    _sessions.pop(session_id, None)
