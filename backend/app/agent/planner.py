"""Planner (F3021) — 사용자 요청을 작업 목록으로 분해한다.

LLM 호출 조건: 자연어 요청에서 조건을 뽑을 때만 (nodes.analyze). 짧은 저장 · 캘린더 등록 요청은 규칙으로 처리한다.
작업 목록 구성, 재계획, 검증 이상 시 재구성, Worker의 계획 변경 요청 반영은 모두 규칙으로 한다.

작업 형식: { id, tool, args, fixed: [사용자 조건으로 고정한 인자], why, ... }
Worker는 fixed 에 든 인자를 바꾸지 않는다.
"""
from .state import AgentState


def data_tasks(state: AgentState) -> list[dict]:
    intent, cond = state["intent"], state["cond"]
    if intent == "query_info":
        from .nodes import mentioned_entities
        tasks = [{"id": "knowledge", "tool": "search_knowledge", "args": {"query": state["message"]},
                  "fixed": ["query"], "why": "패치 노트 · 위키백과 색인 검색"}]
        names = mentioned_entities(state["message"])
        if names:
            tasks.append({"id": "videos:question", "tool": "search_guide_videos",
                          "args": {"keywords": names, "set_number": "$current_set"}, "fixed": ["set_number"],
                          "why": "질문에 나온 챔피언 · 시너지 공략 영상"})
        return tasks
    if intent == "calendar_register":
        return [{"id": "register", "tool": "register_plan", "args": {"plan_id": "$saved_plan_id"},
                 "fixed": ["plan_id"], "why": "저장한 계획을 캘린더에 등록"}]

    duo = intent == "plan" and cond.get("mode") == "duo"
    count = 1 if intent == "query_rank" else state["count"]
    tasks = [{"id": "recent:me", "tool": "get_recent_matches", "role": "me",
              "args": {"riot_id": cond["riot_id"], "count": count}, "fixed": ["riot_id", "count"],
              "why": f"나의 최근 {count}판"}]
    if duo:
        tasks.append({"id": "recent:partner", "tool": "get_recent_matches", "role": "partner",
                      "args": {"riot_id": cond["partner_riot_id"], "count": count}, "fixed": ["riot_id", "count"],
                      "why": f"친구의 최근 {count}판"})
    if intent in ("plan", "query_stats", "advice"):
        tasks.append({"id": "details", "tool": "get_match_detail", "args": {"match_id": "$each", "puuids": "$players"},
                      "fixed": ["match_id", "puuids"], "why": "매치마다 상세 (이미 받은 매치는 재사용)"})
    if intent in ("query_rank", "query_stats", "advice") or (intent == "plan" and cond.get("target_tier")):
        tasks.append({"id": "rank", "tool": "get_rank",
                      "args": {"puuid": "$me_puuid", "mode": "duo" if duo else "solo"},
                      "fixed": ["puuid", "mode"], "why": "현재 티어 · LP"})
    if intent == "plan":
        tasks.append({"id": "schedule", "tool": "list_schedule", "args": {"play_date": cond["play_date"]},
                      "fixed": ["play_date"], "why": "그날 이미 잡힌 일정"})
    if intent == "advice":
        from .nodes import mentioned_entities
        names = mentioned_entities(state["message"])
        if names:
            tasks.append({"id": "videos:question", "tool": "search_guide_videos",
                          "args": {"keywords": names, "set_number": "$current_set"}, "fixed": ["set_number"],
                          "why": "질문에 나온 챔피언 · 시너지 공략 영상"})
    return tasks


def video_task(deck: dict, set_number: int) -> dict:
    """추천 덱의 공략 영상 작업. 키워드는 고정 인자가 아니다 — Worker가 실패 시 후보 안에서 바꿀 수 있다."""
    words = [w for w in (deck.get("carry"), deck.get("partner_carry"), *(deck.get("traits") or []))
             if w and len(w) >= 2]
    words = list(dict.fromkeys(words))
    first = words[:1] or ["롤체"]
    return {"id": f"videos:{deck['deck']}", "tool": "search_guide_videos",
            "args": {"keywords": first, "set_number": set_number}, "fixed": ["set_number"],
            "candidates": {"keywords": words[1:]}, "why": f"'{deck['deck']}' 공략 영상"}


def brief(tasks: list[dict]) -> list[dict]:
    """이벤트에 싣는 작업 목록 (Planner → Worker 메시지)"""
    return [{"id": t["id"], "tool": t["tool"], "args": t["args"], "fixed": t.get("fixed", []),
             **({"candidates": t["candidates"]} if t.get("candidates") else {})} for t in tasks]
