"""Planner · Worker 구조의 노드 (F3021) — 분석 · 판단 · 응답은 nodes.py 를 함께 쓴다.

    analyze → plan(Planner: 작업 목록) → work(Worker) → verify(로깅 Agent 판정 읽기)
      ├─ 이상 → plan_fix(Planner: 작업 목록 재구성) → work → verify
      └─ judge(Planner) ─┬─ 재계획 → plan → work …
                         ├─ 충족 → enrich(Planner: 영상 작업 ↔ Worker, 계획 변경 요청 반영) → respond
                         └─ 그 밖 → respond
"""
from langchain_core.runnables import RunnableConfig

from .. import events, settings
from ..stores import eval_store
from . import planner, worker
from .nodes import _em
from .state import AgentState


def plan(state: AgentState, config: RunnableConfig) -> dict:
    em = _em(config)
    replanning = state.get("verdict") == "replan"
    em.stage_start("plan", attempt=state.get("step_idx", 0) if replanning else 0)
    out = {}
    if not replanning:
        cond = state["cond"]
        duo = state["intent"] == "plan" and cond.get("mode") == "duo"
        level, count = (settings.DUO_STEPS if duo else settings.SOLO_STEPS)[0]
        if state["intent"] in ("query_stats", "advice"):
            count = settings.PROFILE_MATCHES
        out = {"step_idx": 0, "count": cond.get("match_count") or count, "duo_level": level,
               "data": {}, "details": {}, "failures": [], "replans": [], "rebuilds": 0, "checkpoints": 0}
    tasks = planner.data_tasks({**state, **out})
    em.emit(events.TASK_LIST, "plan", sender="planner", receiver="worker", tasks=planner.brief(tasks),
            reason="재계획" if replanning else "최초 계획")
    em.stage_end("plan", steps=[{"tool": t["tool"], "why": t["why"]} for t in tasks])
    return {**out, "plan_steps": tasks}


def work(state: AgentState, config: RunnableConfig) -> dict:
    em = _em(config)
    em.stage_start("work", attempt=state.get("step_idx", 0), count=state.get("count"))
    out = worker.run_data_tasks(em, state["plan_steps"], state, rebuilt=bool(state.get("rebuilds")))
    em.stage_end("work", failures=len(out.get("failures") or []), fatal=(out.get("fatal") or {}).get("code"))
    return out


def verify(state: AgentState, config: RunnableConfig) -> dict:
    """로깅 Agent에게 검증을 요청하고 판정 저장소를 읽는다. 로깅 Agent가 없으면 판정 없이 진행한다."""
    em = _em(config)
    n = (state.get("checkpoints") or 0) + 1
    ck = f"v{n}"
    em.emit(events.VERIFY_REQUEST, "verify", checkpoint=ck)
    ev = eval_store.get(em.run_id, ck)
    if ev is None:
        em.emit(events.VERIFICATION, "verify", checkpoint=ck, verdict="unavailable",
                reason="로깅 Agent 판정 없음 (연결되지 않음) — 검증 없이 진행")
        return {"checkpoints": n, "verification": None}
    em.emit(events.VERIFICATION, "verify", checkpoint=ck, verdict=ev["verdict"],
            warnings=[w["message"] for w in ev["warnings"]], reason=ev.get("reason"))
    return {"checkpoints": n, "verification": ev}


def route_after_verify(state: AgentState) -> str:
    ev = state.get("verification")
    if state.get("fatal"):
        return "judge"
    if ev and ev["verdict"] == "anomaly" and (state.get("rebuilds") or 0) < settings.REBUILD_LIMIT:
        return "plan_fix"
    return "judge"


def plan_fix(state: AgentState, config: RunnableConfig) -> dict:
    """로깅 Agent가 이상으로 판정하면 Planner가 작업 목록을 다시 구성한다 (이미 확보한 결과는 재사용)."""
    em = _em(config)
    em.stage_start("plan", rebuild=True)
    tasks = planner.data_tasks(state)
    warns = [w["message"] for w in state["verification"]["warnings"]]
    em.emit(events.TASK_LIST, "plan", sender="planner", receiver="worker", tasks=planner.brief(tasks),
            reason="로깅 Agent 이상 판정에 따른 작업 목록 재구성: " + "; ".join(warns))
    em.stage_end("plan", steps=[{"tool": t["tool"], "why": t["why"]} for t in tasks], rebuild=True)
    return {"plan_steps": tasks, "rebuilds": (state.get("rebuilds") or 0) + 1}


def route_after_judge(state: AgentState) -> str:
    v = state.get("verdict")
    if v == "replan":
        return "plan"
    if v == "ok" and state["intent"] == "plan":
        return "enrich"
    return "respond"


def enrich(state: AgentState, config: RunnableConfig) -> dict:
    """Planner가 영상 작업을 주고, Worker가 해결하지 못해 계획 변경을 요청하면 다음 추천 덱으로 바꿔 다시 맡긴다."""
    em = _em(config)
    em.stage_start("enrich")
    result = dict(state["result"])
    recs = result.get("recommended") or []
    set_no = next((d.get("set_number") for d in state["details"].values() if d.get("set_number")), None)
    worker_llm = config["configurable"].get("worker_llm", settings.WORKER_LLM)
    if recs and set_no:
        for i, deck in enumerate(recs[:2]):
            task = planner.video_task(deck, set_no)
            task["plan_change_possible"] = i + 1 < min(len(recs), 2)
            em.emit(events.TASK_LIST, "enrich", sender="planner", receiver="worker", tasks=planner.brief([task]),
                    reason="보조 정보" if i == 0 else "Worker 계획 변경 요청 반영 — 다음 추천 덱")
            out = worker.run_video_task(em, task, worker_llm)
            result["videos"], result["videos_note"] = out["videos"], out.get("note")
            if out["videos"] or not out.get("plan_change") or not task["plan_change_possible"]:
                break
    em.stage_end("enrich", videos=len(result.get("videos") or []))
    return {"result": result}
