"""대표 시나리오 검증 (명세 4.7) — 시나리오를 실행하고 결과 · 실행 로그를 docs/verification/ 에 저장한다.

실행 (프로젝트 루트에서, 가상환경 Python으로):
    .venv/Scripts/python scripts/run_scenarios.py --riot-id "이름#태그"
    .venv/Scripts/python scripts/run_scenarios.py --riot-id "이름#태그" --partner "친구#태그" --no-mask

· 결과 요약: docs/verification/scenarios.md
· 실행 로그 샘플: docs/verification/samples/<시나리오>.json  (요청 1건의 전체 이벤트)
· 기본으로 Riot ID 전체(게임 이름 + 태그)를 가린다(--no-mask 로 끔).
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app.agent import memory                     # noqa: E402
from app.agent.service import run_chat           # noqa: E402
from app.events import bus                       # noqa: E402
from app.logging_agent import logging_agent      # noqa: E402
from app.stores import plan_store                # noqa: E402
from app.tools import cache                      # noqa: E402

OUT = ROOT / "docs" / "verification"


def scenarios(me: str, partner: str) -> list[dict]:
    return [
        {"id": "01_no_tool", "case": "Tool이 필요 없는 요청", "turns": ["안녕! 뭐 할 수 있어?"],
         "expect": "Tool 호출 0회, 계획 단계 생략, 사용법 안내"},
        {"id": "02_ask_back", "case": "조건이 모자라 되묻는 요청", "turns": ["10시 반까지만 랭겜 할 수 있어"],
         "expect": "Tool 호출 전에 시작 시각 · 날짜 · Riot ID를 되묻는다"},
        {"id": "03_satisfied_once", "case": "제약을 한 번에 충족하는 요청",
         "turns": [f"{me} 최근 30판 기준으로 토요일 8시부터 10시 반까지 랭겜 계획 짜줘"],
         "expect": "재계획 0회, 추천 덱 · 가능 판수 · 저장 초안"},
        {"id": "04_replan", "case": "재계획이 필요한 요청",
         "turns": [f"{me} 토요일 8시부터 10시 반까지 평균 4등 안쪽 덱으로 계획 짜줘. 목표는 플래티넘"],
         "expect": "20판에서 충족 덱이 없으면 범위를 넓혀 재계획, 이미 받은 매치 재사용, 판당 필요 LP"},
        {"id": "05_limit", "case": "재계획 상한에 도달하는 요청",
         "turns": [f"{me} 토요일 8시부터 10시 반까지 평균 1등 덱으로만 계획 짜줘"],
         "expect": "재계획 3회 후 멈추고 사유와 함께 기준 완화를 되묻는다"},
        {"id": "06_tool_failure", "case": "Tool 하나가 실패하는 요청 (YouTube 키 없음)",
         "turns": [f"{me} 토요일 8시부터 10시 반까지 랭겜 계획 짜줘"], "no_youtube": True,
         "expect": "영상 검색만 INVALID_KEY로 실패하고 나머지 계획은 정상 응답"},
        {"id": "07_followup", "case": "대화 맥락 유지 (바뀐 조건만 갱신)",
         "turns": [f"{me} 토요일 8시부터 10시 반까지 랭겜 계획 짜줘", "같은 날인데 9시부터로 바꿔줘", "그걸로 저장해줘"],
         "expect": "날짜 · Riot ID는 유지하고 시작 시각만 21:00으로 갱신, 저장 시 계획 저장"},
        {"id": "08_duo_fallback", "case": "더블업 근거 대체 순서",
         "turns": [f"{me}, 친구 {partner}이랑 일요일 9시부터 11시까지 더블업 계획 짜줘"],
         "expect": "같은 팀 판 → 각자 더블업 판 → 각자 솔로 판 순으로 근거를 낮추고 그 사실을 밝힌다"},
    ]


def masker(enabled: bool, ids: list[str]):
    """Riot ID 전체를 가린다 — 첫 번째는 '플레이어', 두 번째(친구)는 '친구'. 답변 속 게임 이름만 나온 곳도 가린다."""
    labels = ["플레이어", "친구"]
    pairs = []
    for i, rid in enumerate(x for x in ids if x and "#" in x):
        name = rid.split("#")[0]
        label = labels[min(i, len(labels) - 1)]
        pairs += [(rid, f"{label}#****"), (name, label)]

    def mask(obj):
        if not enabled:
            return obj
        s = json.dumps(obj, ensure_ascii=False)
        for a, b in pairs:
            s = s.replace(a, b)
        return json.loads(s)
    return mask


def summarize(r: dict) -> dict:
    tr = r["trace"]
    return {
        "status": r["status"], "elapsed_ms": r["elapsed_ms"],
        "tool_calls": sum(e["type"] == "tool_call" for e in tr),
        "tool_failures": [f"{e['data']['tool']}:{e['data']['code']}" for e in tr
                          if e["type"] == "tool_result" and not e["data"]["ok"]],
        "replans": [f"{e['data']['attempt']}회: {e['data']['change']}" for e in tr if e["type"] == "replan"],
        "reused": sum(e["data"].get("count", 0) for e in tr if e["type"] == "reuse"
                      and e["data"].get("tool") == "get_match_detail"),
        "intent": next((e["data"]["value"] for e in tr if e["type"] == "llm_decision"), None),
        "stages": [e["stage"] for e in tr if e["type"] == "stage_start"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--riot-id", required=True)
    ap.add_argument("--partner", default="테스트계정#KR1", help="더블업 시나리오의 친구 Riot ID")
    ap.add_argument("--no-mask", action="store_true")
    ap.add_argument("--only", help="시나리오 id 앞부분 (예: 04)")
    args = ap.parse_args()
    mask = masker(not args.no_mask, [args.riot_id, args.partner])
    logging_agent.start(bus)        # 서버와 같이 로깅 Agent를 연결해 검증 · 판정까지 기록한다

    (OUT / "samples").mkdir(parents=True, exist_ok=True)
    rows = []
    for sc in scenarios(args.riot_id, args.partner):
        if args.only and not sc["id"].startswith(args.only):
            continue
        saved_key = None
        if sc.get("no_youtube"):
            saved_key = os.environ.pop("YOUTUBE_API_KEY", None)
            with cache._conn() as c:                       # 캐시가 있으면 키 없이도 성공하므로 비운다
                c.execute("DELETE FROM video_cache")
        sid, turns = None, []
        try:
            for msg in sc["turns"]:
                r = run_chat(msg, sid)
                sid = r["session_id"]
                turns.append({"message": msg, "reply": r["reply"], "summary": summarize(r),
                              "draft_plan": r["draft_plan"], "saved": r["saved"], "trace": r["trace"]})
        finally:
            if saved_key is not None:
                os.environ["YOUTUBE_API_KEY"] = saved_key
            memory.clear(sid) if sid else None
            for t in turns:                     # 시험 중 저장한 계획은 지운다 (실제 계획 목록을 어지럽히지 않게)
                if t.get("saved"):
                    plan_store.delete(t["saved"]["plan"]["plan_id"])
        (OUT / "samples" / f"{sc['id']}.json").write_text(
            json.dumps(mask({"case": sc["case"], "expect": sc["expect"], "session_id": sid, "turns": turns}),
                       ensure_ascii=False, indent=2), encoding="utf-8")
        rows.append((sc, mask(turns)))
        last = turns[-1]["summary"]
        print(f"[{sc['id']}] {sc['case']} → {last['status']} · Tool {last['tool_calls']}회 · "
              f"재계획 {len(last['replans'])} · 실패 {last['tool_failures']} · {last['elapsed_ms']}ms")

    lines = ["# 대표 시나리오 검증 결과", "",
             f"> `scripts/run_scenarios.py`로 {datetime.now():%Y-%m-%d %H:%M}에 실행한 결과. "
             "요청별 전체 실행 로그는 `samples/` 폴더에 있다.", ""]
    lines += ["| # | 경우 | 상태 | Tool 호출 | 재계획 | Tool 실패 | 시간 |", "|---|---|---|---|---|---|---|"]
    for sc, turns in rows:
        s = turns[-1]["summary"]
        lines.append(f"| {sc['id'][:2]} | {sc['case']} | `{s['status']}` | {s['tool_calls']} | "
                     f"{len(s['replans'])} | {', '.join(s['tool_failures']) or '-'} | {s['elapsed_ms'] / 1000:.1f}초 |")
    for sc, turns in rows:
        lines += ["", f"## {sc['id'][:2]}. {sc['case']}", "", f"**기대한 동작:** {sc['expect']}", ""]
        for t in turns:
            s = t["summary"]
            lines += [f"**요청:** {t['message']}", "",
                      f"- 의도: `{s['intent']}` · 상태: `{s['status']}` · 단계: {' → '.join(s['stages'])}",
                      f"- Tool 호출 {s['tool_calls']}회 · 재사용한 매치 상세 {s['reused']}건"
                      + (f" · 실패: {', '.join(s['tool_failures'])}" if s["tool_failures"] else ""),
                      *( [f"- 재계획: {' / '.join(s['replans'])}"] if s["replans"] else []),
                      "", "```text", t["reply"].strip(), "```", ""]
        lines += ["**실제 동작과의 차이:** (확인 후 작성)", ""]
    (OUT / "scenarios.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"\n저장: {OUT / 'scenarios.md'}")


if __name__ == "__main__":
    main()
