"""대화 요청 1건 처리 — 그래프 실행, 실행 과정(trace) 수집, 대화 맥락 저장"""
import time
import uuid

from .. import events, settings
from . import memory
from .graph import graphs


def run_chat(message: str, session_id: str | None = None, arch: str | None = None,
             worker_llm: bool | None = None) -> dict:
    """arch: 'planner_worker'(기본, AGENT_ARCH) / 'single'. worker_llm: Worker의 LLM 판단 켜기 (기본 WORKER_LLM)"""
    arch = arch or settings.AGENT_ARCH
    worker_llm = settings.WORKER_LLM if worker_llm is None else worker_llm
    session_id = session_id or uuid.uuid4().hex[:12]
    run_id = uuid.uuid4().hex[:8]
    em = events.Emitter(session_id, run_id)

    # 화면 표시용 수집기 — 로깅 Agent와 별개인 또 하나의 구독자다 (로깅 Agent가 꺼져 있어도 화면은 동작)
    trace: list[dict] = []
    unsubscribe = events.bus.subscribe(
        lambda e: trace.append(e.to_dict()) if e.run_id == run_id else None)

    t0 = time.perf_counter()
    em.emit(events.RUN_START, None, message=message, arch=arch, worker_llm=worker_llm)
    try:
        state = graphs[arch].invoke(
            {"session_id": session_id, "message": message, "memory": memory.load(session_id)},
            config={"configurable": {"emitter": em, "worker_llm": worker_llm}, "recursion_limit": 60})
        memory.save(session_id, state["memory"])
        out = {"reply": state.get("reply", ""), "status": state.get("status", "ok"),
               "intent": state.get("intent"), "result": _public(state.get("result")),
               "draft_plan": state.get("draft_plan"), "saved": state.get("saved")}
    except Exception:
        out = {"reply": "처리 중 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.", "status": "error",
               "intent": None, "result": None, "draft_plan": None, "saved": None}
    elapsed = round((time.perf_counter() - t0) * 1000)
    em.emit(events.RUN_END, None, status=out["status"], elapsed_ms=elapsed)
    unsubscribe()
    return {"session_id": session_id, "run_id": run_id, "arch": arch, "elapsed_ms": elapsed,
            "trace": trace, **out}


def _public(result: dict | None) -> dict | None:
    """화면에 넘길 판단 근거. 내부 식별자(puuid)는 넘기지 않는다."""
    if not result:
        return result
    return {k: v for k, v in result.items() if k not in ("games", "partner_games")}
