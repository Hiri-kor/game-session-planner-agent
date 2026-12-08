"""Worker (F3021) — Planner의 작업 목록을 Tool 호출로 수행한다.

LLM 호출 조건: Tool이 '인자를 고치면 결과가 달라질 수 있는 실패'(결과 없음 NO_DATA, 대상 없음 NOT_FOUND,
잘못된 입력 BAD_ARGUMENT)를 돌려줬고, 그 작업에 고정되지 않은 인자가 있을 때만. 정상 경로에서는 LLM을 부르지 않는다.
LLM에 넘기지 않는 실패: API 키 오류 · 호출 한도(치명적), 필수 인자 누락, 고정 인자만 있는 작업 → 규칙으로 처리.
재시도는 같은 Tool로만, WORKER_RETRY_LIMIT 안에서. 고정 인자는 바꾸지 않는다.
스스로 해결하지 못한 실패는 사유와 함께 Planner에게 올린다 (plan_change_request).
"""
import time
from concurrent.futures import ThreadPoolExecutor

from .. import events, settings
from ..tools.base import BAD_ARGUMENT, INVALID_KEY, NO_DATA, NOT_FOUND, RATE_LIMIT
from . import llm
from .nodes import DETAIL_WORKERS, call_tool, fix_riot_id, question_videos, run_simple_task

FATAL = {INVALID_KEY, RATE_LIMIT}
RECOVERABLE = {NO_DATA, NOT_FOUND, BAD_ARGUMENT}


def _report(em, task, ok, code=None, **extra):
    em.emit(events.TASK_RESULT, "work", task_id=task["id"], tool=task["tool"], ok=ok, code=code, **extra)


def _decision(em, task, action, reason, used_llm, **extra):
    em.emit(events.WORKER_DECISION, "work", task_id=task["id"], tool=task["tool"], action=action,
            reason=reason, llm=used_llm, **extra)


def run_data_tasks(em, tasks: list[dict], state: dict, rebuilt: bool) -> dict:
    """데이터 수집 작업들. 실패 코드는 모두 고정 인자 작업이라 LLM 없이 규칙으로 처리한다."""
    data = dict(state.get("data") or {})
    details = dict(state.get("details") or {})
    failures = list(state.get("failures") or [])
    cond = dict(state.get("cond") or {})
    inject = "" if rebuilt else settings.FAULT_INJECTION

    for t in tasks:
        if t["tool"] in ("search_knowledge", "register_plan"):
            out = run_simple_task(em, "query_info" if t["tool"] == "search_knowledge" else "calendar_register",
                                  state, data, failures, "work")
            err = (out["data"].get("knowledge_error") or out["data"].get("register_error"))
            _report(em, t, err is None, err["code"] if err else None)
            if err and err["code"] in RECOVERABLE:
                _decision(em, t, "skip", "고정 인자만 있는 작업이라 인자를 고칠 수 없음 — LLM에 넘기지 않음", False)
            return {"data": out["data"], "details": details, "failures": out["failures"]}

    # ① 최근 매치
    for t in [t for t in tasks if t["tool"] == "get_recent_matches"]:
        role, args = t["role"], t["args"]
        if data.get(f"{role}_count") == args["count"] and data.get(f"{role}_ids") is not None:
            em.emit(events.REUSE, "work", tool="get_recent_matches", role=role, count=args["count"])
            _report(em, t, True, reused=True)
            continue
        r = call_tool(em, "get_recent_matches", args, "work")
        if inject == "duplicate_call" and role == "me":
            call_tool(em, "get_recent_matches", args, "work")          # 시험용 결함: 같은 입력으로 한 번 더
        if not r["ok"]:
            code = r["error"]["code"]
            failures.append({"tool": "get_recent_matches", "role": role, "code": code})
            _report(em, t, False, code)
            if code == NOT_FOUND:
                _decision(em, t, "escalate", "Riot ID는 사용자 조건으로 고정된 인자라 바꿀 수 없음 — 되묻기 필요", False)
                return {"fatal": {"code": "RIOT_ID_NOT_FOUND", "role": role, "riot_id": args["riot_id"]},
                        "failures": failures, "data": data, "details": details}
            if code in FATAL or code == BAD_ARGUMENT:
                _decision(em, t, "stop", "치명적 실패 — LLM에 넘기지 않고 멈춤", False)
                return {"fatal": {"code": code, "message": r["error"]["message"]},
                        "failures": failures, "data": data, "details": details}
            _decision(em, t, "skip", "최근 매치가 없음 — 고정 인자라 고칠 수 없어 빈 목록으로 진행", False)
            data[f"{role}_ids"], data[f"{role}_count"] = [], args["count"]
            continue
        d = r["data"]
        data.update({f"{role}_puuid": d["puuid"], f"{role}_ids": d["match_ids"], f"{role}_count": args["count"],
                     f"{role}_returned": d["returned"], f"{role}_note": d["note"]})
        cond = fix_riot_id(cond, role, args["riot_id"], d["riot_id"])
        _report(em, t, True, returned=d["returned"])

    # ② 매치 상세 — $each 를 매치 ID로 펼친다
    t = next((t for t in tasks if t["tool"] == "get_match_detail"), None)
    if t:
        me, partner = data.get("me_puuid"), data.get("partner_puuid")
        my_ids, pt_ids = data.get("me_ids") or [], data.get("partner_ids") or []
        reused, todo = 0, []
        for mid in dict.fromkeys(my_ids + pt_ids):
            want = [p for p, ids in ((me, my_ids), (partner, pt_ids)) if p and mid in ids]
            if all(p in details.get(mid, {}).get("players", {}) for p in want):
                reused += 1
            else:
                todo.append((mid, want))
        with ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as pool:
            results = list(pool.map(lambda j: call_tool(em, "get_match_detail",
                                                        {"match_id": j[0], "puuids": j[1]}, "work"), todo))
        failed = 0
        for (mid, _), r in zip(todo, results):
            if not r["ok"]:
                code = r["error"]["code"]
                failures.append({"tool": "get_match_detail", "match_id": mid, "code": code})
                failed += 1
                if code in FATAL:
                    _report(em, t, False, code)
                    _decision(em, t, "stop", "치명적 실패 — LLM에 넘기지 않고 멈춤", False)
                    return {"fatal": {"code": code, "message": r["error"]["message"]},
                            "failures": failures, "data": data, "details": details}
                continue
            d = r["data"]
            entry = details.setdefault(mid, {"queue_id": d["queue_id"], "set_number": d["set_number"], "players": {}})
            for p in d["players"]:
                entry["players"][p["puuid"]] = p
        if reused:
            em.emit(events.REUSE, "work", tool="get_match_detail", count=reused)
        if failed:
            _decision(em, t, "skip", f"매치 {failed}판 조회 실패 — 고정 인자라 고칠 수 없어 그 판만 제외", False)
        _report(em, t, True, fetched=len(todo), reused=reused, failed=failed)

    # ③ 랭크 · ④ 일정
    for t in tasks:
        if t["tool"] == "get_rank" and "rank" not in data and "rank_error" not in data and data.get("me_puuid"):
            r = call_tool(em, "get_rank", {"puuid": data["me_puuid"], "mode": t["args"]["mode"]}, "work")
            data["rank" if r["ok"] else "rank_error"] = r["data"] if r["ok"] else r["error"]["code"]
            _report(em, t, r["ok"], None if r["ok"] else r["error"]["code"])
        if t["tool"] == "list_schedule" and "schedule" not in data and "schedule_error" not in data:
            r = call_tool(em, "list_schedule", t["args"], "work")
            data["schedule" if r["ok"] else "schedule_error"] = r["data"]["events"] if r["ok"] else r["error"]["code"]
            _report(em, t, r["ok"], None if r["ok"] else r["error"]["code"])
        if t["id"] == "videos:question" and "videos" not in data:
            data["videos"] = question_videos(em, state["message"], "work")
            _report(em, t, True, videos=len(data["videos"]))

    if inject == "unplanned_call" and data.get("me_puuid") and not any(t["tool"] == "get_rank" for t in tasks):
        call_tool(em, "get_rank", {"puuid": data["me_puuid"], "mode": "solo"}, "work")   # 시험용 결함: 계획에 없던 호출
    return {"data": data, "details": details, "failures": failures, "cond": cond}


def run_video_task(em, task: dict, worker_llm: bool) -> dict:
    """공략 영상 작업 — 키워드는 고정 인자가 아니므로 결과 없음이면 LLM이 후보 안에서 고쳐 다시 부를 수 있다."""
    args = dict(task["args"])
    tried = [args["keywords"]]
    retries = 0
    while True:
        r = call_tool(em, "search_guide_videos", args, "enrich")
        if r["ok"]:
            _report(em, task, True, videos=len(r["data"]["videos"]), keywords=args["keywords"])
            return {"videos": r["data"]["videos"], "keywords": args["keywords"]}
        err = r["error"]
        _report(em, task, False, err["code"], keywords=args["keywords"])
        if err["code"] not in RECOVERABLE:
            _decision(em, task, "skip", "치명적 실패 — LLM에 넘기지 않음", False)
            return {"videos": [], "note": err["message"]}
        remaining = [w for w in task.get("candidates", {}).get("keywords", []) if [w] not in tried]
        if not worker_llm:
            _decision(em, task, "skip", "Worker LLM 판단이 꺼져 있어 규칙으로 건너뜀", False)
            return {"videos": [], "note": err["message"]}
        if retries >= settings.WORKER_RETRY_LIMIT:
            _decision(em, task, "request_plan_change", f"재시도 상한({settings.WORKER_RETRY_LIMIT}회) 도달", False)
            em.emit(events.PLAN_CHANGE_REQUEST, "enrich", task_id=task["id"], reason="재시도 상한 도달")
            return {"videos": [], "plan_change": "재시도 상한 도달", "note": err["message"]}

        t0 = time.perf_counter()
        try:
            d = llm.worker_decide({**task, "args": args, "plan_change_possible": task.get("plan_change_possible")},
                                  err, {"keywords": remaining}, tried)
        except Exception:
            _decision(em, task, "skip", "LLM 판단 실패 — 건너뜀", True)
            return {"videos": [], "note": err["message"]}
        ms = round((time.perf_counter() - t0) * 1000)
        if d.action == "retry":
            new_kw = [w for w in ((d.new_args or {}).get("keywords") or []) if w in remaining][:3]
            if not new_kw:
                _decision(em, task, "skip", f"LLM이 후보 밖의 값을 골라 무시함 ({d.reason})", True, ms=ms)
                return {"videos": [], "note": err["message"]}
            args = {**args, "keywords": new_kw, "set_number": task["args"]["set_number"]}   # 고정 인자 유지
            tried.append(new_kw)
            retries += 1
            _decision(em, task, "retry", d.reason, True, ms=ms, new_args={"keywords": new_kw})
            continue
        _decision(em, task, d.action, d.reason, True, ms=ms)
        if d.action == "request_plan_change":
            em.emit(events.PLAN_CHANGE_REQUEST, "enrich", task_id=task["id"], reason=d.reason)
            return {"videos": [], "plan_change": d.reason, "note": err["message"]}
        return {"videos": [], "note": err["message"]}
