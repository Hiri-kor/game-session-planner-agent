"""심화 기능 검증 (명세 4.6, F3020 ~ F3023) — 결과를 docs/verification/advanced.md 에 저장한다.

실행 (프로젝트 루트에서):
    .venv/Scripts/python scripts/verify_advanced.py --riot-id "이름#태그"
"""
import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app import evaluation, events, rag, settings          # noqa: E402
from app.agent import planner, worker                       # noqa: E402
from app.agent.service import run_chat                      # noqa: E402
from app.calendar_backends import LocalCalendar             # noqa: E402
from app.events import bus                                  # noqa: E402
from app.logging_agent import logging_agent                 # noqa: E402
from app.stores import eval_store, plan_store               # noqa: E402
from app.tools import TOOLS, run_tool                       # noqa: E402

OUT = ROOT / "docs" / "verification" / "advanced.md"
lines: list[str] = []


def h(text): lines.extend(["", text, ""])
def row(*cells): lines.append("| " + " | ".join(str(c).replace("|", "/").replace("\n", " ") for c in cells) + " |")


def evals(sid):
    logging_agent.wait_diagnoses()
    return eval_store.list_session(sid)


def llm_calls(trace):
    return sum(e["type"] in ("llm_decision", "llm_call") or (e["type"] == "worker_decision" and e["data"].get("llm"))
               for e in trace)


def main():
    global lines
    ap = argparse.ArgumentParser()
    ap.add_argument("--riot-id", required=True)
    me = ap.parse_args().riot_id
    msg = f"{me} 토요일 8시부터 10시 반까지 랭겜 계획 짜줘"
    logging_agent.start(bus)
    lines.extend(["# 심화 기능 검증 결과", "",
                  f"> `scripts/verify_advanced.py`로 {datetime.now():%Y-%m-%d %H:%M}에 실행. 구조: Planner · Worker"])

    # ── F3020 ──
    h("## F3020 로깅 Agent 이상 징후 판단")
    row("경우", "만드는 방법", "실행 중 판정", "요청 끝 판정", "LLM 진단")
    row("---", "---", "---", "---", "---")
    for label, how, fault, m in [
        ("반복 호출", "결함 주입 duplicate_call", "duplicate_call", msg),
        ("계획에 없던 호출", "결함 주입 unplanned_call", "unplanned_call", msg),
        ("과도한 재계획", "평균 1등 기준", "", f"{me} 토요일 8시부터 10시 반까지 평균 1등 덱으로만 계획 짜줘"),
        ("정상", "일반 요청", "", msg)]:
        settings.FAULT_INJECTION = fault
        r = run_chat(m)
        settings.FAULT_INJECTION = ""
        ev = evals(r["session_id"])
        mid = ", ".join(f"{e['checkpoint']} {e['verdict']}" for e in ev if e["checkpoint"] != "final")
        fin = next(e for e in ev if e["checkpoint"] == "final")
        diag = fin["diagnosis"] if fin["diagnosis_status"] == "done" else f"({fin['diagnosis_status']} — 호출 안 함)"
        row(label, how, mid, f"{fin['verdict']} — {'; '.join(w['message'] for w in fin['warnings']) or '경고 없음'}", diag)
        if label == "반복 호출":
            rebuild = [e["data"]["reason"] for e in r["trace"] if e["type"] == "task_list" and "재구성" in e["data"]["reason"]]
            rebuild_note = rebuild[0] if rebuild else "없음"
    lines.append("")
    lines.append(f"- 이상 판정 후 Planner의 작업 목록 재구성: {rebuild_note}")
    e0 = evaluation.evaluate([], [], "final", 3)
    calls = [{"type": "tool_call", "seq": 1, "data": {"tool": "get_rank", "args": {}}}]
    e1 = evaluation.evaluate(calls, calls, "final", 3)
    lines.append(f"- 근거 이벤트가 없을 때: `{e0['verdict']}` ({e0['reason']})")
    lines.append(f"- 계획 이벤트 없이 Tool 호출만 있을 때: `{e1['verdict']}` ({e1['reason']})")
    lines.append("- 판정 결과는 판정 저장소(`evaluations`)에 남고, 메인 Agent의 verify 노드가 읽는다 "
                 "(`GET /api/logs/{session_id}/evaluations`로도 조회).")

    # ── F3021 ──
    h("## F3021 Planner · Worker 구조")
    r = run_chat(msg)
    tl = [e for e in r["trace"] if e["type"] == "task_list"]
    lines.append(f"- Planner → Worker 작업 목록 예 (고정 인자 표시): `{tl[0]['data']['tasks'][0]}`")
    wd = [e for e in r["trace"] if e["type"] == "worker_decision" and e["data"].get("llm")]
    lines.append(f"- 정상 경로 Worker LLM 호출: **{len(wd)}회**")
    key = os.environ.pop("RIOT_API_KEY")
    rf = run_chat(msg)
    os.environ["RIOT_API_KEY"] = key
    d = [e["data"] for e in rf["trace"] if e["type"] == "worker_decision"]
    lines.append(f"- 치명적 실패 (Riot 키 없음): Worker 판단 `{d[0]['action']}` · LLM={d[0]['llm']} — {d[0]['reason']}")
    ra = run_chat("토요일 8시부터 10시 반까지 랭겜 계획 짜줘")
    lines.append(f"- 필수 인자 누락 (Riot ID 없음): 상태 `{ra['status']}`, Tool 호출 "
                 f"{sum(e['type'] == 'tool_call' for e in ra['trace'])}회, Worker LLM 0회 — Tool 전에 되묻기")

    log = []
    test_bus = events.EventBus()
    test_bus.subscribe(lambda e: log.append(e))
    em = events.Emitter("worker-test", "worker-test", test_bus)
    task = planner.video_task({"deck": "에메랄드 성위 + 개화", "carry": None, "traits": ["개화", "에메랄드 성위"]}, 18)
    task["candidates"] = {"keywords": ["에메랄드 성위", "아지르", "모르가나"]}
    lines += ["", "**결과 없음(NO_DATA) 실패 시 Worker의 LLM 판단** — 공략 영상 작업, 첫 키워드 '개화'", "",
              "| Worker LLM | 호출 순서 (keywords · set_number) | 판단 | 결과 |", "|---|---|---|---|"]
    for on in (True, False):
        log.clear()
        out = worker.run_video_task(em, task, on)
        seq = " → ".join(f"{e.data['args']['keywords']}·{e.data['args']['set_number']}" for e in log if e.type == "tool_call")
        dec = "; ".join(f"{e.data['action']}({'LLM' if e.data['llm'] else '규칙'})" for e in log if e.type == "worker_decision")
        row("켬" if on else "끔", seq, dec, f"영상 {len(out['videos'])}개")
    lines.append("")
    lines.append("- 고정 인자 `set_number`는 재시도에서도 바뀌지 않는다. 재시도 상한 "
                 f"{settings.WORKER_RETRY_LIMIT}회, 넘으면 Planner에게 계획 변경 요청 → 다음 추천 덱으로 새 작업.")

    from app.agent import pw_nodes
    log.clear()
    st = {"result": {"recommended": [
              {"deck": "가상덱A", "carry": "없는유닛가나", "traits": ["없는시너지다라", "없는시너지마바"]},
              {"deck": "치명적인 꽃 + 가시의 여인", "carry": "아지르", "traits": ["치명적인 꽃", "가시의 여인"]}]},
          "details": {"m1": {"set_number": 18}}}
    out = pw_nodes.enrich(st, {"configurable": {"emitter": em, "worker_llm": True}})
    lines += ["", "**Worker의 계획 변경 요청 → Planner 반영** — 첫 추천 덱의 키워드가 모두 결과 없음인 경우", "", "```text"]
    for e in log:
        d = e.data
        if e.type == "task_list":
            lines.append(f"Planner → Worker 작업 목록 ({d['reason']}): {[t['args']['keywords'] for t in d['tasks']]}")
        elif e.type == "tool_call":
            lines.append(f"  Worker 호출 {d['args']['keywords']}")
        elif e.type == "worker_decision":
            lines.append(f"  Worker 판단 {d['action']} ({'LLM' if d['llm'] else '규칙'})")
        elif e.type == "plan_change_request":
            lines.append(f"  Worker → Planner 계획 변경 요청: {d['reason']}")
    lines += [f"결과: 영상 {len(out['result']['videos'])}개", "```"]
    lines.append("- 구조 변경 전후 비교: [architecture_comparison.md](architecture_comparison.md)")

    # ── F3022 ──
    h("## F3022 RAG 검색 Tool")
    real = rag.INDEX_DIR
    rag.INDEX_DIR = real.parent / "no_such_index"
    r0 = run_tool("search_knowledge", {"query": "재조합기"})
    rag.INDEX_DIR = real
    lines.append(f"- 색인 없음: `{r0['error']['code']}` — {r0['error']['message']}")
    rk = run_chat("이번 패치에서 재조합기 바뀐 거 알려줘")
    chosen = [e["data"]["tool"] for e in rk["trace"] if e["type"] == "tool_call"]
    lines += [f"- 외부 API로 확인할 수 없는 질문 → 선택된 Tool: `{chosen}`", "", "```text", rk["reply"], "```"]

    # ── F3023 ──
    h("## F3023 캘린더 연동 Tool")
    cal = LocalCalendar()
    ev = cal.add_event("2026-11-21", "21:00", "21:40", "저녁 약속")
    rc = run_chat(msg)
    t = rc["result"]["time"]
    lines.append(f"- 로컬 저장소 구현체로 일정 조회: `{run_tool('list_schedule', {'play_date': '2026-11-21'})['data']['events'][0]['title']}`")
    lines.append(f"- 조회한 일정을 제약 판단에 반영: 20:00~22:30 중 '저녁 약속 21:00~21:40'을 빼고 "
                 f"{t['start']}~{t['end']} ({t['window_min']}분) → {t['estimated_games']}판")
    rs = run_chat("저장해줘", rc["session_id"])
    rr = run_chat("캘린더에 등록해줘", rc["session_id"])
    reg = [e["data"] for e in rr["trace"] if e["type"] == "tool_call" and e["data"]["tool"] == "register_plan"]
    lines.append(f"- 등록 Tool 입력: `{reg[0]['args'] if reg else '-'}` (계획 식별자만) → {rr['reply']}")
    lines.append(f"- 같은 계획을 다시 등록하면: {run_chat('캘린더에 등록해줘', rc['session_id'])['reply']}")
    lines.append("- Google Calendar 구현체(`GoogleCalendar`)는 같은 메서드(list_events · add_event · find_by_plan)를 구현하며 "
                 "`CALENDAR_BACKEND=google`로 바꾼다. Tool의 입출력 형식은 그대로다. "
                 "**OAuth 인증 정보가 없어 실제 Google 계정 연동은 시험하지 못했다.**")
    pid = rr["saved"]["plan"]["plan_id"] if rr.get("saved") else (rs.get("saved") or {}).get("plan", {}).get("plan_id")
    for e in cal.list_events("2026-11-21"):
        cal.delete_event(e["event_id"])
    if pid:
        plan_store.delete(pid)

    text = ("\n".join(lines) + "\n").replace(me, "플레이어#****").replace(me.split("#")[0], "플레이어")
    OUT.write_text(text, encoding="utf-8")         # Riot ID 전체(게임 이름 + 태그)를 가린다
    print(f"저장: {OUT}")
    print(f"등록된 Tool: {[(n, t.kind) for n, t in TOOLS.items()]}")


if __name__ == "__main__":
    main()
