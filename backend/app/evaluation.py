"""이상 징후 판정 규칙 (F3020) — 로깅 Agent가 실행 로그를 근거로 판정한다. LLM을 쓰지 않는다.

· 반복 호출: 같은 Tool이 같은 입력으로 두 번 이상 호출됨
· 계획에 없던 호출: 계획(작업 목록)에 없는 Tool이 호출됨
· 과도한 재계획: 요청 1건에서 재계획이 상한에 도달함 (요청 끝 판정에서만)
근거가 되는 이벤트가 없으면 '이상 없음'이 아니라 '판정 불가'로 남긴다.
"""
import json
from collections import Counter

NORMAL, ANOMALY, UNDETERMINABLE = "normal", "anomaly", "undeterminable"


def planned_tools(events: list[dict]) -> set[str]:
    """계획 단계가 남긴 Tool 목록 — 단일 구조는 plan 종료 이벤트, Planner · Worker 구조는 작업 목록 이벤트"""
    tools = set()
    for e in events:
        d = e.get("data") or {}
        if e["type"] == "stage_end" and e.get("stage") == "plan":
            tools |= {s.get("tool") for s in d.get("steps") or []}
        if e["type"] == "task_list":
            tools |= {t.get("tool") for t in d.get("tasks") or []}
    tools.discard(None)
    return tools


def evaluate(segment: list[dict], run_events: list[dict], scope: str, replan_limit: int) -> dict:
    """segment: 판정할 구간의 이벤트, run_events: 요청 1건의 지금까지 이벤트 (계획 확인용)
    scope: 'checkpoint' (실행 중 검증) / 'final' (요청 끝)"""
    calls = [e for e in segment if e["type"] == "tool_call"]
    stats = {"events": len(segment), "tool_calls": len(calls)}
    if not segment:
        return {"verdict": UNDETERMINABLE, "warnings": [], "reason": "근거가 되는 이벤트가 없음", "stats": stats}
    plan = planned_tools(run_events)
    if calls and not plan:
        return {"verdict": UNDETERMINABLE, "warnings": [],
                "reason": "Tool 호출은 있지만 계획 이벤트가 없어 계획 대비 판정을 할 수 없음", "stats": stats}

    warnings = []
    keys = Counter((e["data"].get("tool"), json.dumps(e["data"].get("args"), sort_keys=True, ensure_ascii=False))
                   for e in calls)
    for (tool, args), n in keys.items():
        if n > 1:
            warnings.append({"type": "repeated_call", "tool": tool, "args": json.loads(args), "count": n,
                             "message": f"{tool}이(가) 같은 입력으로 {n}번 호출됨"})
    unplanned = Counter(e["data"].get("tool") for e in calls if e["data"].get("tool") not in plan)
    for tool, n in unplanned.items():
        warnings.append({"type": "unplanned_call", "tool": tool, "count": n,
                         "message": f"계획에 없던 {tool}이(가) {n}번 호출됨"})
    if scope == "final":
        replans = sum(e["type"] == "replan" for e in run_events)
        stats["replans"] = replans
        if replans >= replan_limit:
            warnings.append({"type": "excessive_replan", "count": replans,
                             "message": f"재계획이 상한({replan_limit}회)에 도달함"})
    return {"verdict": ANOMALY if warnings else NORMAL, "warnings": warnings, "reason": None, "stats": stats}
