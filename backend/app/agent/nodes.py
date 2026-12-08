"""메인 Agent 노드 — 분석 → 계획 → 실행 → 판단(→ 재계획) → 보조 정보 → 응답

각 노드는 단계 진입·종료를 이벤트로 발행한다(F3012). 이벤트 발행기는 config 로 받는다
— 노드는 누가 이벤트를 구독하는지 알지 못한다.
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor

from langchain_core.runnables import RunnableConfig

from .. import events, settings
from ..stores import plan_store
from ..tools import ddragon, run_tool
from ..tools.base import BAD_ARGUMENT, INVALID_KEY, NO_RANK, NOT_FOUND, RATE_LIMIT
from . import llm, memory, stats
from .state import AgentState

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
FATAL_CODES = {INVALID_KEY, RATE_LIMIT, BAD_ARGUMENT}
DETAIL_WORKERS = 4      # 매치 상세 동시 조회 수 — 초당 약 10회로 Riot 한도(초당 20회) 안쪽

COND_LABEL = {"riot_id": "내 Riot ID (이름#태그)", "partner_riot_id": "친구의 Riot ID",
              "play_date": "날짜", "start_time": "시작 시각", "end_time": "끝내야 하는 시각",
              "saved_plan": "등록할 계획"}

# Planner의 LLM 호출 조건: 규칙으로 의도를 알 수 있는 짧은 요청은 LLM을 부르지 않는다
RULE_INTENTS = [
    (re.compile(r"^\s*(그걸로|이걸로|그거|이거|방금 거)?\s*(계획\s*)?저장(해\s*줘|해|할게|하자)?\s*[.!?]*\s*$"), "save"),
    (re.compile(r"(캘린더|달력|구글\s*캘린더|일정)에?\s*(등록|추가|넣어)"), "calendar_register"),
]
TOOL_INTENTS = ("plan", "query_rank", "query_stats", "query_info", "calendar_register")
CLEAR_PREF = re.compile(r"(선호|특정)\s*(덱|시너지|조합)?\s*(없이|빼고|상관\s*없|말고)|아무\s*덱|덱\s*상관\s*없")


def _em(config: RunnableConfig) -> events.Emitter:
    return config["configurable"]["emitter"]


def _short(v):
    return v[:8] + "…" if isinstance(v, str) and len(v) > 20 else v


def _brief(args: dict) -> dict:
    return {k: ([_short(x) for x in v] if isinstance(v, list) else _short(v)) for k, v in args.items()}


def call_tool(em: events.Emitter, name: str, args: dict, stage: str = "execute") -> dict:
    em.emit(events.TOOL_CALL, stage, tool=name, args=_brief(args))
    t = time.perf_counter()
    r = run_tool(name, args)
    ms = round((time.perf_counter() - t) * 1000)
    em.emit(events.TOOL_RESULT, stage, tool=name, ok=r["ok"], ms=ms,
            code=None if r["ok"] else r["error"]["code"],
            message=None if r["ok"] else r["error"]["message"],
            cached=r["data"].get("cached") if r["ok"] else None)
    return r


def _clean(a: llm.Analysis) -> tuple[dict, list[str]]:
    """LLM 출력 중 형식이 틀린 값은 버린다 (임의로 고치지 않는다)."""
    d = a.model_dump()
    dropped = []
    for k in ("play_date",):
        if d.get(k) and not DATE_RE.match(d[k]):
            dropped.append(k); d[k] = None
    for k in ("start_time", "end_time", "partner_start_time", "partner_end_time"):
        if d.get(k) and not TIME_RE.match(d[k]):
            dropped.append(k); d[k] = None
    for k in ("riot_id", "partner_riot_id"):
        if d.get(k) and "#" not in d[k]:
            dropped.append(k); d[k] = None
    if d.get("match_count") is not None and not 1 <= d["match_count"] <= 60:
        dropped.append("match_count"); d["match_count"] = None
    return d, dropped


# ── 1. 요청 분석 (F3005) ──────────────────────────────────────
def analyze(state: AgentState, config: RunnableConfig) -> dict:
    em = _em(config)
    em.stage_start("analyze")
    mem = state["memory"]
    for pattern, intent in RULE_INTENTS:
        if pattern.search(state["message"]):
            reason = f"짧은 요청이 '{intent}' 규칙과 일치해 LLM을 부르지 않음"
            em.emit(events.RULE_DECISION, "analyze", decision="intent", value=intent, reason=reason)
            missing = []
            if intent == "calendar_register" and not (mem.get("last_saved_plan_id") or mem.get("draft_plan")):
                missing = ["saved_plan"]
            em.stage_end("analyze", intent=intent, reason=reason, conditions=mem.get("cond") or {}, missing=missing)
            return {"intent": intent, "intent_reason": reason, "cond": mem.get("cond") or {},
                    "changed": [], "missing": missing}
    try:
        t = time.perf_counter()
        a = llm.analyze(state["message"], mem.get("cond") or {}, mem.get("history"))
        ms = round((time.perf_counter() - t) * 1000)
    except llm.LLMConfigError:
        em.stage_end("analyze", error="LLM_KEY_MISSING")
        return {"intent": "error", "fatal": {"code": "LLM_KEY_MISSING"}}
    except Exception as e:
        # 401: GMS 키가 틀렸거나 토큰이 소진됨 — 기다려도 해결되지 않으므로 설정 안내로 구분한다
        code = "LLM_AUTH" if getattr(e, "status_code", None) == 401 else "LLM_ERROR"
        em.stage_end("analyze", error=code)
        return {"intent": "error", "fatal": {"code": code}}

    extracted, dropped = _clean(a)
    cond, changed = memory.merge(mem.get("cond") or {}, extracted)
    # 이번 요청에서 말한 모드가 이전 맥락보다 우선한다 ("그럼 솔로로 해줘")
    if extracted.get("mode") == "solo" and not extracted.get("partner_riot_id"):
        cond["mode"] = "solo"
        for k in ("partner_riot_id", "partner_start_time", "partner_end_time"):
            cond.pop(k, None)
    elif cond.get("partner_riot_id") or extracted.get("mode") == "duo":
        cond["mode"] = "duo"
    cond.setdefault("mode", "solo")
    # "선호 덱 없이", "아무 덱이나" — 선호 조건을 지운다 (LLM은 값을 지우는 법을 표현하기 어려워 규칙으로 처리)
    if CLEAR_PREF.search(state["message"]) and cond.get("preferred_trait"):
        cond.pop("preferred_trait")
        changed.append("preferred_trait")
    # 길이("2시간 정도")와 시작 시각이 있으면 끝 시각을 계산한다 — 끝 시각을 직접 말했으면 그대로 둔다
    if cond.get("duration_minutes") and cond.get("start_time") and not extracted.get("end_time") \
            and ({"duration_minutes", "start_time"} & set(changed)):
        cond["end_time"] = stats.fmt(stats.to_minutes(cond["start_time"]) + cond["duration_minutes"])
        changed.append("end_time")

    em.emit(events.LLM_DECISION, "analyze", decision="intent", value=a.intent,
            reason=a.intent_reason, ms=ms)

    missing = []
    if a.intent in ("plan", "query_rank", "query_stats") and not cond.get("riot_id"):
        missing.append("riot_id")
    if a.intent == "calendar_register" and not (mem.get("last_saved_plan_id") or mem.get("draft_plan")):
        missing.append("saved_plan")
    if a.intent == "plan":
        if cond.get("mode") == "duo" and not cond.get("partner_riot_id"):
            missing.append("partner_riot_id")
        for k in ("play_date", "start_time", "end_time"):
            if not cond.get(k):
                missing.append(k)

    em.stage_end("analyze", intent=a.intent, reason=a.intent_reason,
                 extracted={k: v for k, v in extracted.items()
                            if v is not None and k not in ("intent", "intent_reason")},
                 changed=changed, dropped=dropped, conditions=cond, missing=missing)
    return {"intent": a.intent, "intent_reason": a.intent_reason, "cond": cond,
            "changed": changed, "missing": missing}


def route_after_analyze(state: AgentState) -> str:
    if state.get("fatal") or state.get("missing") or state["intent"] in ("save", "smalltalk", "followup"):
        return "respond"
    if state["intent"] == "advice" and not state["cond"].get("riot_id"):
        return "respond"                 # Riot ID를 모르면 일반 조언만 (Tool 없이)
    return "plan"


def mentioned_entities(message: str) -> list[str]:
    """메시지에 나온 현재 세트 챔피언 · 시너지 이름 (공략 영상 키워드) — 규칙"""
    try:
        a = ddragon.assets()
    except Exception:
        return []
    names = sorted(set(a.get("champions", {})) | set(a.get("traits", {})), key=len, reverse=True)
    found = []
    for n in names:
        if len(n) >= 2 and n in message and not any(n in f for f in found):
            found.append(n)
    return found[:3]


# ── 2. 작업 계획 수립 (F3006) ─────────────────────────────────
def plan(state: AgentState, config: RunnableConfig) -> dict:
    """의도와 조건으로 필요한 Tool과 순서를 정한다. 필요 없는 Tool은 넣지 않는다."""
    em = _em(config)
    em.stage_start("plan")
    intent, cond = state["intent"], state["cond"]
    duo = intent == "plan" and cond.get("mode") == "duo"
    steps_cfg = settings.DUO_STEPS if duo else settings.SOLO_STEPS
    level, count = steps_cfg[0]
    if intent in ("query_stats", "advice"):
        count = settings.PROFILE_MATCHES        # 분석 · 코칭은 표본을 넉넉히 (매치 상세는 캐시)
    if cond.get("match_count"):
        count = cond["match_count"]

    steps = []
    if intent == "query_rank":
        steps = [{"tool": "get_recent_matches", "why": "Riot ID → puuid (최근 1판만)"},
                 {"tool": "get_rank", "why": "현재 티어·LP"}]
    elif intent == "query_info":
        steps = [{"tool": "search_knowledge", "why": "패치 노트 · 위키백과 색인에서 근거 문서"}]
        if mentioned_entities(state["message"]):
            steps.append({"tool": "search_guide_videos", "why": "질문에 나온 챔피언 · 시너지 공략 영상"})
    elif intent == "calendar_register":
        steps = [{"tool": "register_plan", "why": "저장한 계획을 캘린더에 등록 (계획 식별자만 전달)"}]
    else:
        who = "나 · 친구" if duo else "나"
        steps.append({"tool": "get_recent_matches", "why": f"{who}의 최근 {count}판 매치 ID"})
        steps.append({"tool": "get_match_detail", "why": "매치마다 순위 · 플레이 시간 · 시너지"})
        if intent in ("query_stats", "advice"):
            steps.append({"tool": "get_rank", "why": "현재 티어 · LP (코칭 근거)"})
        if intent == "advice" and mentioned_entities(state["message"]):
            steps.append({"tool": "search_guide_videos", "why": "질문에 나온 챔피언 · 시너지 공략 영상"})
        if intent == "plan":
            if cond.get("target_tier"):
                steps.append({"tool": "get_rank", "why": "목표 티어까지 남은 LP"})
            steps.append({"tool": "list_schedule", "why": "그날 이미 잡힌 일정 (가능 시간에서 뺌)"})
            steps.append({"tool": "search_guide_videos", "why": "추천 덱이 정해지면 공략 영상"})

    em.stage_end("plan", steps=steps, mode=cond.get("mode"), count=count, duo_level=level)
    return {"plan_steps": steps, "step_idx": 0, "count": count, "duo_level": level,
            "data": {}, "details": {}, "failures": [], "replans": []}


# ── 3. Tool 호출 및 결과 통합 (F3007) ─────────────────────────
def execute(state: AgentState, config: RunnableConfig) -> dict:
    em = _em(config)
    em.stage_start("execute", attempt=state.get("step_idx", 0), count=state.get("count"))
    intent, cond = state["intent"], state["cond"]
    data = dict(state.get("data") or {})
    details = dict(state.get("details") or {})
    failures = list(state.get("failures") or [])

    if intent in ("query_info", "calendar_register"):
        out = run_simple_task(em, intent, state, data, failures, "execute")
        em.stage_end("execute", failures=len(failures))
        return out

    count = 1 if intent == "query_rank" else state["count"]

    roles = [("me", cond["riot_id"])]
    if intent == "plan" and cond.get("mode") == "duo":
        roles.append(("partner", cond["partner_riot_id"]))

    # ① 후보 조회 — 같은 범위로 이미 조회했으면 다시 부르지 않는다
    for role, rid in roles:
        if data.get(f"{role}_count") == count and data.get(f"{role}_ids") is not None:
            em.emit(events.REUSE, "execute", tool="get_recent_matches", role=role, count=count)
            continue
        r = call_tool(em, "get_recent_matches", {"riot_id": rid, "count": count})
        if not r["ok"]:
            code = r["error"]["code"]
            failures.append({"tool": "get_recent_matches", "role": role, "code": code})
            if code == NOT_FOUND:
                em.stage_end("execute", fatal="RIOT_ID_NOT_FOUND")
                return {"fatal": {"code": "RIOT_ID_NOT_FOUND", "role": role, "riot_id": rid},
                        "failures": failures, "data": data}
            if code in FATAL_CODES:
                em.stage_end("execute", fatal=code)
                return {"fatal": {"code": code, "message": r["error"]["message"]},
                        "failures": failures, "data": data}
            data[f"{role}_ids"], data[f"{role}_count"] = [], count     # NO_DATA 등: 빈 목록으로 진행
            continue
        d = r["data"]
        data.update({f"{role}_puuid": d["puuid"], f"{role}_ids": d["match_ids"],
                     f"{role}_count": count, f"{role}_returned": d["returned"], f"{role}_note": d["note"]})
        cond = fix_riot_id(cond, role, rid, d["riot_id"])

    # ② 상세정보 — 이미 확보한 매치는 다시 부르지 않는다 (F3009)
    if intent in ("plan", "query_stats", "advice"):
        me, partner = data.get("me_puuid"), data.get("partner_puuid")
        my_ids, pt_ids = data.get("me_ids") or [], data.get("partner_ids") or []
        reused, todo = 0, []
        for mid in dict.fromkeys(my_ids + pt_ids):          # 순서 유지 중복 제거
            want = [p for p, ids in ((me, my_ids), (partner, pt_ids)) if p and mid in ids]
            have = details.get(mid, {}).get("players", {})
            if all(p in have for p in want):
                reused += 1
            else:
                todo.append((mid, want))
        with ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as pool:
            results = list(pool.map(
                lambda job: call_tool(em, "get_match_detail", {"match_id": job[0], "puuids": job[1]}), todo))
        fetched = len(todo)
        for (mid, _), r in zip(todo, results):
            if not r["ok"]:
                code = r["error"]["code"]
                failures.append({"tool": "get_match_detail", "match_id": mid, "code": code})
                if code in (INVALID_KEY, RATE_LIMIT):
                    em.stage_end("execute", fatal=code)
                    return {"fatal": {"code": code, "message": r["error"]["message"]},
                            "failures": failures, "data": data, "details": details}
                continue                                    # 한 판 실패는 사유만 남기고 계속
            d = r["data"]
            entry = details.setdefault(mid, {"queue_id": d["queue_id"], "set_number": d["set_number"],
                                             "players": {}})
            for p in d["players"]:
                entry["players"][p["puuid"]] = p
        if reused:
            em.emit(events.REUSE, "execute", tool="get_match_detail", count=reused)
        data["detail_fetched"] = data.get("detail_fetched", 0) + fetched

    # ③ 랭크 — 필요할 때만, 한 번만
    need_rank = intent in ("query_rank", "query_stats", "advice") or (intent == "plan" and cond.get("target_tier"))
    if need_rank and "rank" not in data and "rank_error" not in data and data.get("me_puuid"):
        mode = "duo" if (intent == "plan" and cond.get("mode") == "duo") else "solo"
        r = call_tool(em, "get_rank", {"puuid": data["me_puuid"], "mode": mode})
        if r["ok"]:
            data["rank"] = r["data"]
        else:
            data["rank_error"] = r["error"]["code"]
            failures.append({"tool": "get_rank", "code": r["error"]["code"]})

    # 조언 질문에 챔피언 · 시너지가 나오면 공략 영상
    if intent == "advice" and "videos" not in data:
        data["videos"] = question_videos(em, state["message"], "execute")

    # ④ 그날 일정 — 계획 의도일 때 한 번만
    if intent == "plan" and "schedule" not in data and "schedule_error" not in data:
        r = call_tool(em, "list_schedule", {"play_date": cond["play_date"]})
        if r["ok"]:
            data["schedule"] = r["data"]["events"]
        else:
            data["schedule_error"] = r["error"]["code"]
            failures.append({"tool": "list_schedule", "code": r["error"]["code"]})

    em.stage_end("execute", matches={k: len(data.get(f"{k}_ids") or []) for k, _ in roles},
                 details_total=len(details), failures=len(failures))
    return {"data": data, "details": details, "failures": failures, "cond": cond}


def question_videos(em, message: str, stage: str) -> list:
    """질문에 나온 챔피언 · 시너지의 공략 영상 (없으면 빈 목록)"""
    names = mentioned_entities(message)
    if not names:
        return []
    try:
        set_no = ddragon.assets().get("set")
    except Exception:
        return []
    if not set_no:
        return []
    v = call_tool(em, "search_guide_videos", {"keywords": names, "set_number": set_no}, stage)
    return v["data"]["videos"] if v["ok"] else []


def fix_riot_id(cond: dict, role: str, sent: str, canonical: str) -> dict:
    """Tool이 조사를 떼고 찾은 경우 등 — 실제 Riot ID로 조건을 고쳐 둔다 (다음 요청부터 바로 맞는 ID를 쓴다)"""
    key = "riot_id" if role == "me" else "partner_riot_id"
    if canonical and canonical != sent and cond.get(key) == sent:
        cond = {**cond, key: canonical}
    return cond


def run_simple_task(em, intent: str, state: AgentState, data: dict, failures: list, stage: str) -> dict:
    """Tool 하나로 끝나는 의도 — 지식 검색(+ 질문에 나온 챔피언 · 시너지 공략 영상), 캘린더 등록"""
    if intent == "query_info":
        r = call_tool(em, "search_knowledge", {"query": state["message"]}, stage)
        if r["ok"]:
            data["knowledge"] = r["data"]["results"]
        else:
            data["knowledge_error"] = {"code": r["error"]["code"], "message": r["error"]["message"]}
            failures.append({"tool": "search_knowledge", "code": r["error"]["code"]})
        data["videos"] = question_videos(em, state["message"], stage)
        return {"data": data, "failures": failures}

    # calendar_register — 저장하지 않은 초안이면 실행 흐름이 먼저 저장한다 (저장은 Tool이 아님)
    mem = state["memory"]
    plan_id = mem.get("last_saved_plan_id")
    if not plan_id and mem.get("draft_plan"):
        plan, overlaps = plan_store.create(mem["draft_plan"])
        plan_id = plan["plan_id"]
        data["auto_saved"] = {"plan": plan, "overlaps": overlaps}
    r = call_tool(em, "register_plan", {"plan_id": plan_id}, stage)
    if r["ok"]:
        data["registered"] = r["data"]
    else:
        data["register_error"] = {"code": r["error"]["code"], "message": r["error"]["message"]}
        failures.append({"tool": "register_plan", "code": r["error"]["code"]})
    data["plan_id"] = plan_id
    return {"data": data, "failures": failures}


# ── 4. 제약 적합성 판단 + 재계획 (F3008, F3009) ───────────────
def _recommend(state: AgentState) -> dict:
    cond, data, details = state["cond"], state["data"], state["details"]
    thr = cond.get("max_avg_placement") or settings.DEFAULT_MAX_AVG_PLACEMENT
    pref = cond.get("preferred_trait")
    me, partner = data.get("me_puuid"), data.get("partner_puuid")
    duo = cond.get("mode") == "duo"
    level = state.get("duo_level")
    out = {"threshold": {"max_avg_placement": thr, "min_samples": settings.MIN_SAMPLES},
           "mode": "duo" if duo else "solo"}

    if not duo:
        games, excluded = stats.games_of(details, me, settings.SOLO_QUEUES)
        passed, failed = stats.deck_stats(games, thr, settings.MIN_SAMPLES, pref)
        out.update(basis="최근 솔로 판 (랭크 + 일반)", games=games, excluded_modes=dict(excluded),
                   recommended=passed[:3], excluded_decks=failed[:5])
        return out

    out["basis"] = settings.DUO_LEVEL_LABEL[level]
    if level == 1:
        games = stats.together_games(details, me, partner) if partner else []
        passed, failed = stats.deck_stats(games, thr, settings.MIN_SAMPLES, pref)
        out.update(games=games, recommended=passed[:3], excluded_decks=failed[:5], excluded_modes={})
        return out
    queues = settings.DUO_QUEUES if level == 2 else settings.SOLO_QUEUES
    my_games, ex1 = stats.games_of(details, me, queues)
    pt_games, ex2 = stats.games_of(details, partner, queues) if partner else ([], {})
    out["partner_excluded_modes"] = dict(ex2)
    my_pass, my_fail = stats.deck_stats(my_games, thr, settings.MIN_SAMPLES, pref)
    pt_pass, pt_fail = stats.deck_stats(pt_games, thr, settings.MIN_SAMPLES, None)
    recommended = []
    if my_pass and pt_pass:
        recommended = [{"deck": f"{my_pass[0]['deck']} / {pt_pass[0]['deck']}",
                        "me": my_pass[0], "partner": pt_pass[0],
                        "carry": my_pass[0].get("carry"), "partner_carry": pt_pass[0].get("carry"),
                        "traits": my_pass[0]["traits"]}]
    out.update(games=my_games, partner_games=pt_games, recommended=recommended,
               excluded_decks=[{**d, "who": "나"} for d in my_fail[:3]]
               + [{**d, "who": "친구"} for d in pt_fail[:3]],
               excluded_modes=dict(ex1), partner_has_qualifying=bool(pt_pass), me_has_qualifying=bool(my_pass))
    return out


def judge(state: AgentState, config: RunnableConfig) -> dict:
    em = _em(config)
    em.stage_start("judge", attempt=state.get("step_idx", 0))
    if state.get("fatal"):
        em.stage_end("judge", verdict="fail", reason=state["fatal"]["code"])
        return {"verdict": "fail"}

    intent, cond, data = state["intent"], state["cond"], state.get("data") or {}
    if intent in ("query_info", "calendar_register"):
        em.stage_end("judge", verdict="ok")
        return {"verdict": "ok", "result": None}
    if intent == "query_rank":
        em.stage_end("judge", verdict="ok", rank=data.get("rank"), rank_error=data.get("rank_error"))
        return {"verdict": "ok", "result": {"rank": data.get("rank"), "rank_error": data.get("rank_error")}}

    if intent in ("query_stats", "advice"):
        prof = stats.profile(state["details"], data.get("me_puuid"))
        result = {"profile": prof, "rank": data.get("rank"), "rank_error": data.get("rank_error"),
                  "note": data.get("me_note"), "videos": data.get("videos")}
        em.stage_end("judge", verdict="ok", games_used=prof["games_used"])
        return {"verdict": "ok", "result": result}

    # ── 세션 계획 ──
    my_win = stats.window(cond["start_time"], cond["end_time"])
    win = my_win
    if cond.get("mode") == "duo":
        pw = stats.window(cond.get("partner_start_time") or cond["start_time"],
                          cond.get("partner_end_time") or cond["end_time"])
        win = stats.intersect(my_win, pw)
        if win is None:        # 시간이 안 겹치면 다시 찾아도 같다 → 재계획하지 않음
            em.stage_end("judge", verdict="infeasible", reason="두 사람의 가능 시간이 겹치지 않음")
            return {"verdict": "infeasible", "result": {"reason": "두 사람의 가능 시간이 겹치지 않습니다."}}

    # 그날 일정과 겹치는 시간은 뺀다 (F3023) — 남은 시간 중 가장 긴 연속 구간을 쓴다
    busy = [ev for ev in (data.get("schedule") or [])
            if stats.intersect(win, stats.window(ev["start_time"], ev["end_time"]))]
    if busy:
        free = stats.free_blocks(win, [stats.window(ev["start_time"], ev["end_time"]) for ev in busy])
        if not free:
            em.stage_end("judge", verdict="infeasible", reason="그날 일정과 겹쳐 가능한 시간이 없음")
            return {"verdict": "infeasible", "result": {"reason": "그날 일정과 겹쳐 가능한 시간이 없습니다.",
                                                        "busy": busy}}
        win = max(free, key=lambda b: b[1] - b[0])

    rec = _recommend(state)
    time_info = stats.time_plan(rec["games"] or [], win)
    time_info.update(start=stats.fmt(win[0]), end=stats.fmt(win[1]))
    if busy:
        time_info["busy"] = [{"title": ev["title"], "start": ev["start_time"], "end": ev["end_time"]} for ev in busy]
        time_info["note"] = "그날 일정과 겹치는 시간을 빼고 가장 긴 연속 구간으로 계산했습니다."
    games_n = time_info.get("estimated_games")

    lp = None
    if cond.get("target_tier"):
        if data.get("rank"):
            lp = stats.lp_plan(data["rank"], cond["target_tier"], cond.get("target_division"), games_n)
        else:
            lp = {"note": "랭크 기록이 없어(배치 전) 판당 필요 LP를 계산하지 않았습니다."
                  if data.get("rank_error") == NO_RANK else "랭크 정보를 가져오지 못했습니다."}

    replans = list(state.get("replans") or [])
    result = {**{k: v for k, v in rec.items() if k not in ("games", "partner_games")},
              "games_used": len(rec["games"] or []),
              "partner_games_used": len(rec.get("partner_games") or []) if cond.get("mode") == "duo" else None,
              "matches_requested": state["count"], "matches_returned": data.get("me_returned"),
              "time": time_info, "lp": lp, "replans": replans,
              "failures": len(state.get("failures") or [])}

    if games_n == 0:
        em.stage_end("judge", verdict="infeasible", reason="가능 시간이 한 판보다 짧음", time=time_info)
        return {"verdict": "infeasible", "result": {**result,
                "reason": f"가능 시간 {time_info['window_min']}분이 한 판({time_info['per_game_min']}분)보다 짧습니다."}}

    summary = dict(verdict=None, recommended=[r["deck"] for r in rec["recommended"]],
                   games_used=result["games_used"], excluded_modes=rec.get("excluded_modes"),
                   threshold=rec["threshold"], estimated_games=games_n, basis=rec["basis"])
    if rec["recommended"]:
        em.stage_end("judge", **{**summary, "verdict": "ok"})
        return {"verdict": "ok", "result": result}

    # 충족하는 후보가 하나도 없을 때만 재계획한다
    duo = cond.get("mode") == "duo"
    steps_cfg = settings.DUO_STEPS if duo else settings.SOLO_STEPS
    idx = state.get("step_idx", 0)
    no_more_matches = (data.get("me_returned") or 0) < state["count"]
    reason = "기준을 넘는 덱이 없음" if result["games_used"] else "분석할 수 있는 판이 없음"
    if duo and state.get("duo_level", 1) > 1 and not rec.get("partner_games"):
        reason = "친구의 현재 세트 판이 없음"
    elif duo and state.get("duo_level", 1) > 1 and not rec.get("games"):
        reason = "나의 현재 세트 판이 없음"
    if idx >= settings.REPLAN_LIMIT:
        em.stage_end("judge", **{**summary, "verdict": "limit"}, reason=reason)
        return {"verdict": "limit", "result": {**result, "reason": reason}}

    nxt_level, nxt_count = steps_cfg[idx + 1]
    if not duo and no_more_matches:     # 더 넓힐 매치가 없으면 범위 확대는 의미가 없다
        em.stage_end("judge", **{**summary, "verdict": "exhausted"}, reason=reason)
        return {"verdict": "exhausted", "result": {**result, "reason": reason + " (최근 매치를 모두 분석함)"}}

    change = (f"분석 범위 {state['count']}판 → {nxt_count}판" if nxt_level == state.get("duo_level")
              else f"근거 '{settings.DUO_LEVEL_LABEL[state['duo_level']]}' → '{settings.DUO_LEVEL_LABEL[nxt_level]}'"
              + (f", 분석 범위 {state['count']}판 → {nxt_count}판" if nxt_count != state["count"] else ""))
    replans.append({"attempt": idx + 1, "reason": reason, "change": change})
    em.stage_end("judge", **{**summary, "verdict": "replan"}, reason=reason)
    em.emit(events.REPLAN, "judge", attempt=idx + 1, limit=settings.REPLAN_LIMIT, reason=reason, change=change)
    return {"verdict": "replan", "step_idx": idx + 1, "count": nxt_count, "duo_level": nxt_level,
            "replans": replans}


def route_after_judge(state: AgentState) -> str:
    v = state.get("verdict")
    if v == "replan":
        return "execute"
    if v == "ok" and state["intent"] == "plan":
        return "enrich"
    return "respond"


# ── 5. 보조 정보 (F3004 호출) ─────────────────────────────────
def enrich(state: AgentState, config: RunnableConfig) -> dict:
    em = _em(config)
    em.stage_start("enrich")
    result = dict(state["result"])
    top = (result.get("recommended") or [None])[0]
    keywords = []
    for k in (top or {}).get("carry"), (top or {}).get("partner_carry"), *((top or {}).get("traits") or [])[:1]:
        if k and len(k) >= 2 and k not in keywords:
            keywords.append(k)
    set_no = next((d.get("set_number") for d in state["details"].values() if d.get("set_number")), None)
    if keywords and set_no:
        r = call_tool(em, "search_guide_videos", {"keywords": keywords[:3], "set_number": set_no}, stage="enrich")
        result["videos"] = r["data"]["videos"] if r["ok"] else []
        result["videos_note"] = None if r["ok"] else r["error"]["message"]
    em.stage_end("enrich", videos=len(result.get("videos") or []))
    return {"result": result}


# ── 6. 최종 응답 (F3011) ──────────────────────────────────────
FATAL_TEXT = {
    "LLM_KEY_MISSING": ("config", "LLM API 키가 설정되지 않았습니다. 프로젝트 루트 .env 의 OPENAI_API_KEY(GMS 키)를 확인해 주세요."),
    "LLM_AUTH": ("config", "LLM(GMS) 키를 쓸 수 없습니다. 토큰이 모두 소진됐거나 키가 만료 · 변경됐을 수 있어요. "
                           "GMS에서 남은 토큰을 확인하고, 새 키를 받았다면 .env 의 OPENAI_API_KEY 를 바꿔 주세요."),
    "LLM_ERROR": ("error", "요청을 분석하지 못했습니다. 잠시 후 다시 시도해 주세요."),
    INVALID_KEY: ("config", "Riot 또는 YouTube API 키가 없거나 만료되었습니다. Riot Development Key는 24시간마다 만료되니 "
                            "Developer Portal에서 재발급한 뒤 .env 를 갱신해 주세요."),
    RATE_LIMIT: ("error", "외부 API 호출 한도를 넘었습니다. 1~2분 뒤 다시 시도해 주세요."),
    BAD_ARGUMENT: ("error", "요청 값의 형식이 맞지 않습니다. 입력을 확인해 주세요."),
}


def _draft(cond: dict, result: dict) -> dict:
    recs = result.get("recommended") or []
    # 계산에 쓴 시간대 (더블업 교집합 · 일정을 뺀 구간) 그대로 저장한다
    return {"mode": cond.get("mode", "solo"), "play_date": cond["play_date"],
            "start_time": result["time"]["start"], "end_time": result["time"]["end"],
            "riot_id": cond["riot_id"], "partner_riot_id": cond.get("partner_riot_id"),
            "decks": [r["deck"] for r in recs[:2]],
            "estimated_games": result["time"].get("estimated_games"),
            "lp_per_game_needed": (result.get("lp") or {}).get("lp_per_game_needed")}


def _template_plan(result: dict, draft: dict | None) -> str:
    """LLM이 실패했을 때 쓰는 응답 — 같은 사실을 그대로 나열한다."""
    t = result["time"]
    lines = [f"근거: {result['basis']} {result['games_used']}판"
             + (f" (제외: {', '.join(f'{k} {v}판' for k, v in result['excluded_modes'].items())})"
                if result.get("excluded_modes") else "")]
    for r in result.get("recommended") or []:
        if "games" in r:
            lines.append(f"· 추천 {r['deck']} — {r['games']}판, 평균 {r['avg_placement']}등")
        else:
            lines.append(f"· 추천 {r['deck']}")
    if t.get("estimated_games") is not None:
        lines.append(f"· 가능 판수 {t['estimated_games']}판 = {t['window_min']}분 ÷ ({t['avg_play_min']}분 + 여유 {t['buffer_min']}분, 가정값)")
    if result.get("lp"):
        lp = result["lp"]
        lines.append(f"· {lp.get('current', '')} → {lp.get('target', '')}: "
                     + (f"판당 평균 +{lp['lp_per_game_needed']} LP 필요" if lp.get("lp_per_game_needed") else lp.get("note", "")))
    for d in (result.get("excluded_decks") or [])[:3]:
        lines.append(f"· 제외 {d['deck']} — {d['reason']}")
    for v in result.get("videos") or []:
        lines.append(f"· 영상 {v['title']} {v['url']}")
    if draft:
        lines.append("이 계획을 저장할까요?")
    return "\n".join(lines)


def respond(state: AgentState, config: RunnableConfig) -> dict:
    em = _em(config)
    em.stage_start("respond")
    mem = state["memory"]
    cond = state.get("cond") or mem.get("cond") or {}
    intent = state.get("intent")
    status, text, draft, saved = "ok", "", None, None
    result = state.get("result")

    if state.get("fatal"):
        f = state["fatal"]
        if f["code"] == "RIOT_ID_NOT_FOUND":
            status = "ask"
            who = "친구의" if f.get("role") == "partner" else ""
            text = f"{who} Riot ID '{f['riot_id']}'를 찾지 못했습니다. '이름#태그' 형식으로 다시 알려 주세요."
            cond = {k: v for k, v in cond.items()
                    if k != ("partner_riot_id" if f.get("role") == "partner" else "riot_id")}
        else:
            status, text = FATAL_TEXT.get(f["code"], ("error", "처리 중 문제가 생겼습니다. 잠시 후 다시 시도해 주세요."))
    elif state.get("missing") == ["saved_plan"]:
        status, text = "ask", "캘린더에 등록할 계획이 아직 없어요. 먼저 세션 계획을 세워 주세요."
    elif state.get("missing"):
        status = "ask"
        need = [COND_LABEL[k] for k in state["missing"]]
        known = []
        if cond.get("riot_id"):
            known.append(f"Riot ID {cond['riot_id']}")
        if cond.get("play_date"):
            known.append(f"{cond['play_date']}")
        if cond.get("duration_minutes"):
            h, m = divmod(cond["duration_minutes"], 60)
            known.append(f"{h}시간{f' {m}분' if m else ''} 플레이" if h else f"{m}분 플레이")
        text = (f"{', '.join(known)}로 알고 있어요. " if known else "") + \
            "계획을 세우려면 " + ", ".join(need) + "이(가) 더 필요해요."
        if "start_time" in state["missing"] and cond.get("duration_minutes") and not cond.get("end_time"):
            text = (f"{', '.join(known)}로 알고 있어요. 몇 시에 시작할지만 알려 주시면 끝 시각과 판수를 계산할게요"
                    + (f" (그 밖에 {', '.join(n for n in need if n not in ('시작 시각', '끝내야 하는 시각'))}도 필요해요)."
                       if [n for n in need if n not in ('시작 시각', '끝내야 하는 시각')] else "."))
        elif "start_time" in state["missing"] and cond.get("end_time"):
            text = (f"{cond['end_time']}까지 끝내야 하는 건 알겠어요. 몇 시에 시작할지 알려 주세요"
                    f" (시작 시각이 있어야 가능 판수를 계산할 수 있어요)."
                    + (f" 그 밖에 {', '.join(n for n in need if n != '시작 시각')}도 필요해요." if len(need) > 1 else ""))
    elif intent == "save":
        draft_prev = mem.get("draft_plan")
        if not draft_prev:
            status, text = "ask", "저장할 계획이 아직 없어요. 먼저 세션 계획을 세워 주세요."
        else:
            plan, overlaps = plan_store.create(draft_prev)
            saved = {"plan": plan, "overlaps": overlaps}
            status = "saved"
            text = f"{plan['play_date']} {plan['start_time']}~{plan['end_time']} 계획을 저장했어요 (#{plan['plan_id']})."
            if overlaps:
                text += " 다만 같은 날 시간이 겹치는 계획이 있어요: " + ", ".join(
                    f"#{o['plan_id']} {o['start_time']}~{o['end_time']}" for o in overlaps)
            text += " 캘린더에도 등록할까요?"
            mem["draft_plan"] = None
            mem["last_saved_plan_id"] = plan["plan_id"]
    elif intent == "query_info":
        data = state.get("data") or {}
        if data.get("knowledge"):
            try:
                text = llm.answer_knowledge(state["message"], data["knowledge"], data.get("videos"),
                                            mem.get("history"))
                em.emit(events.LLM_CALL, "respond", purpose="knowledge_answer")
            except Exception:
                text = "근거 문서를 찾았지만 답변을 만들지 못했습니다. 아래 출처를 확인해 주세요."
            sources = [{"title": r["title"], "url": r["url"]} for r in data["knowledge"]]
            result = {"sources": sources, "videos": data.get("videos") or []}
        else:
            err = data.get("knowledge_error") or {}
            text = ("아직 TFT 자료를 모으지 못했어요 (지식 색인 없음). 관리자가 색인을 만들면 답할 수 있어요."
                    if err.get("code") == "NO_INDEX" else "관련 자료를 찾지 못했어요.")
    elif intent == "calendar_register":
        data = state.get("data") or {}
        if data.get("auto_saved"):
            saved = data["auto_saved"]
            mem["draft_plan"] = None
        if data.get("plan_id"):
            mem["last_saved_plan_id"] = data["plan_id"]
        if data.get("registered"):
            ev, backend = data["registered"]["event"], data["registered"]["backend"]
            where = "Google 캘린더" if backend == "google" else "캘린더"
            status = "saved"
            text = (f"#{data['plan_id']} 계획은 이미 {where}에 있어요" if data["registered"]["already_registered"]
                    else f"#{data['plan_id']} 계획을 {where}에 등록했어요") + \
                f": {ev['play_date']} {ev['start_time']}~{ev['end_time']} · {ev['title']}"
            if data.get("auto_saved"):
                text = "계획을 먼저 저장하고 " + text[0:].lstrip()
        else:
            err = data.get("register_error") or {}
            status = "config" if err.get("code") == INVALID_KEY else "error"
            text = f"캘린더에 등록하지 못했어요: {err.get('message', '알 수 없는 오류')}"
    elif intent == "smalltalk":
        try:
            text = llm.smalltalk(state["message"], cond, mem.get("history"))
            em.emit(events.LLM_CALL, "respond", purpose="smalltalk")
        except Exception:
            text = ("Riot ID와 날짜·시간을 알려 주시면 최근 전적으로 솔로·더블업 세션을 계획해 드려요. "
                    "예: '내 Riot ID는 이름#태그, 토요일 8시부터 10시 반까지 랭겜 계획 짜줘'")
    elif intent == "followup":
        try:
            text = llm.followup(state["message"], mem.get("last_result"), mem.get("history"))
            em.emit(events.LLM_CALL, "respond", purpose="followup")
        except Exception:
            text = "직전 답변을 바탕으로 답하지 못했어요. 조금 더 구체적으로 물어봐 주세요."
    elif intent in ("query_stats", "advice"):
        raw = result or {}
        facts = {}
        if raw.get("profile"):
            facts["최근 판 분석"] = stats.humanize_profile(raw["profile"])
        if raw.get("rank"):
            r = raw["rank"]
            facts["현재 랭크"] = (f"{stats.TIER_KO.get(r['tier'], r['tier'])} {r.get('division') or ''} {r['lp']} LP, "
                              f"{r['wins']}승 {r['losses']}패")
        if cond.get("target_tier"):
            facts["목표 티어"] = stats.TIER_KO.get(cond["target_tier"], cond["target_tier"])
        if raw.get("videos"):
            facts["참고 영상"] = [v["title"] for v in raw["videos"]]
        if intent == "query_stats" and not (raw.get("profile") or {}).get("games_used"):
            text = "분석할 수 있는 최근 랭크 · 일반 판이 없어요. 랭크나 일반 게임을 몇 판 한 뒤 다시 물어봐 주세요."
        else:
            try:
                text = llm.coach(state["message"], facts, mem.get("history"))
                em.emit(events.LLM_CALL, "respond", purpose="coach")
            except Exception:
                p = raw.get("profile") or {}
                text = (f"최근 랭크 · 일반 {p.get('games_used')}판 평균 {p.get('avg_placement')}등, "
                        f"4등 안 {p.get('top4_rate_pct')}%입니다." if p.get("games_used") else
                        "지금은 조언을 만들지 못했어요. 잠시 후 다시 시도해 주세요.")
        if result and result.get("profile"):
            mem["last_result"] = {"profile": result["profile"], "rank": result.get("rank")}
    elif intent == "query_rank":
        result = result or {}
        if result.get("rank"):
            r = result["rank"]
            text = (f"현재 {stats.TIER_KO.get(r['tier'], r['tier'])} {r['division']} {r['lp']} LP"
                    f" ({r['wins']}승 {r['losses']}패)입니다.")
        else:
            text = "해당 랭크 기록이 없습니다 (배치 전)." if result.get("rank_error") == NO_RANK \
                else "랭크 정보를 가져오지 못했습니다."
    else:   # 세션 계획
        v = state.get("verdict")
        if v == "ok":
            draft = _draft(cond, result)
            facts = {k: result.get(k) for k in ("mode", "basis", "games_used", "partner_games_used",
                                                 "excluded_modes", "partner_excluded_modes",
                                                 "threshold", "recommended",
                                                 "excluded_decks", "time", "lp", "replans", "videos",
                                                 "videos_note")}
            facts["basis_note"] = result["basis"] if cond.get("mode") == "duo" and state.get("duo_level", 1) > 1 else None
            facts["draft_plan"] = draft
            mem["last_result"] = memory.compact_result(result)
            try:
                t = time.perf_counter()
                text = llm.reply(facts, mem.get("history"))
                em.emit(events.LLM_CALL, "respond", purpose="plan_reply",
                        ms=round((time.perf_counter() - t) * 1000))
            except Exception:
                text = _template_plan(result, draft)
                em.emit(events.LLM_CALL, "respond", purpose="plan_reply", fallback="template")
        else:
            status = {"limit": "limit", "exhausted": "limit", "infeasible": "infeasible"}.get(v, "error")
            if result:
                mem["last_result"] = memory.compact_result(result)
            reason = (result or {}).get("reason", "조건을 충족하는 덱을 찾지 못했습니다.")
            text = f"조건을 충족하는 계획을 찾지 못했어요: {reason}."
            pref = cond.get("preferred_trait")
            if pref and (result or {}).get("excluded_decks") and \
                    all("선호" in d["reason"] for d in result["excluded_decks"]):
                text = (f"'{pref}'가 들어간 덱 중에는 기준을 넘는 덱이 없었어요. "
                        f"선호를 빼고 전체 덱에서 다시 찾아볼까요? 예: '선호 덱 없이 다시 짜줘'")
                v = "preference"
            elif "친구의 현재 세트 판이 없음" in reason:
                text += (f" 근거를 '{settings.DUO_LEVEL_LABEL[3]}'까지 낮춰 봤지만 친구의 이번 시즌 기록이 없어 "
                         f"조합을 추천할 수 없어요. 친구 없이 솔로 세션으로 계획해 볼까요?")
            elif v == "limit":
                text += f" 재계획을 {settings.REPLAN_LIMIT}회 했지만 기준을 넘는 덱이 없었습니다."
            if v in ("limit", "exhausted") and "친구의" not in reason:
                thr = (result or {}).get("threshold", {}).get("max_avg_placement")
                text += f" 기준 순위({thr}등)를 조금 완화해 볼까요? 예: '평균 {min(8.0, (thr or 4) + 0.5)}등 안쪽으로'"
                if (result or {}).get("excluded_decks"):
                    text += "\n" + "\n".join(f"· {d['deck']} — {d['reason']}" for d in result["excluded_decks"][:3])

    # 대화 맥락 갱신 — Tool 원본은 남기지 않고 요약만
    mem["cond"] = cond
    if draft:
        mem["draft_plan"] = draft
        mem["last_summary"] = {"recommended": draft["decks"], "estimated_games": draft["estimated_games"]}
    mem.setdefault("history", []).append({"user": state["message"][:300], "assistant": text[:600], "status": status})

    em.stage_end("respond", status=status, has_draft=bool(draft), saved=bool(saved))
    return {"reply": text, "status": status, "draft_plan": draft, "saved": saved, "memory": mem,
            "cond": cond, "result": result}
