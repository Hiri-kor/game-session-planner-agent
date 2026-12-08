"""구조 변경 전후 비교 (F3021) — 같은 요청을 세 가지 구성으로 실행해 비교한다.

· single          : 구조 변경 전 (단일 실행 노드, 검증 없음)
· planner_worker  : Planner · Worker + 로깅 Agent 검증, Worker LLM 판단 켬
· pw (LLM 끔)     : Planner · Worker, Worker LLM 판단 끔

실행 (프로젝트 루트에서):
    .venv/Scripts/python scripts/compare_arch.py --riot-id "이름#태그"
결과: docs/verification/architecture_comparison.md
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app.agent import memory                  # noqa: E402
from app.agent.service import run_chat        # noqa: E402
from app.events import bus                    # noqa: E402
from app.logging_agent import logging_agent   # noqa: E402
from app.stores import eval_store, plan_store  # noqa: E402

OUT = ROOT / "docs" / "verification" / "architecture_comparison.md"
CONFIGS = [("구조 변경 전 (single)", "single", True),
           ("Planner · Worker (Worker LLM 켬)", "planner_worker", True),
           ("Planner · Worker (Worker LLM 끔)", "planner_worker", False)]


def measure(r: dict) -> dict:
    tr = r["trace"]
    logging_agent.wait_diagnoses()
    diag = sum(e["diagnosis_status"] in ("done", "failed") for e in eval_store.list_session(r["session_id"]))
    return {
        "status": r["status"], "ms": r["elapsed_ms"],
        "replans": sum(e["type"] == "replan" for e in tr),
        "tools": sum(e["type"] == "tool_call" for e in tr),
        "main_llm": sum(e["type"] in ("llm_decision", "llm_call") for e in tr),
        "worker_llm": sum(e["type"] == "worker_decision" and bool(e["data"].get("llm")) for e in tr),
        "diag_llm": diag,
        "messages": sum(e["type"] in ("task_list", "task_result", "worker_decision", "plan_change_request",
                                      "verify_request", "verification") for e in tr),
        "stages": len([e for e in tr if e["type"] == "stage_start"]),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--riot-id", required=True)
    me = ap.parse_args().riot_id
    requests = [("한 번에 충족", f"{me} 최근 30판 기준으로 토요일 8시부터 10시 반까지 랭겜 계획 짜줘"),
                ("재계획 필요", f"{me} 토요일 8시부터 10시 반까지 평균 4등 안쪽 덱으로 계획 짜줘. 목표는 플래티넘"),
                ("상한 도달", f"{me} 토요일 8시부터 10시 반까지 평균 1등 덱으로만 계획 짜줘"),
                ("Tool 불필요", "안녕, 뭐 할 수 있어?"),
                ("저장 (규칙 처리)", "저장해줘")]
    logging_agent.start(bus)
    rows = []
    for label, arch, wl in CONFIGS:
        sid = None
        for rlabel, msg in requests:
            r = run_chat(msg, sid if rlabel.startswith("저장") else None, arch=arch, worker_llm=wl)
            if rlabel == "한 번에 충족":
                sid = r["session_id"]
            if r.get("saved"):                  # 시험 중 저장한 계획은 지운다
                plan_store.delete(r["saved"]["plan"]["plan_id"])
            m = measure(r)
            rows.append((label, rlabel, m))
            print(f"{label:<34} {rlabel:<14} {m}")
        memory.clear(sid) if sid else None

    lines = ["# 구조 변경 전후 비교 (F3021)", "",
             f"> `scripts/compare_arch.py`로 {datetime.now():%Y-%m-%d %H:%M}에 실행. 매치 상세는 캐시된 상태라 "
             "응답 시간은 LLM 호출과 흐름 차이가 주로 반영된다.", "",
             "| 구성 | 요청 | 상태 | 재계획 | Tool 호출 | 메인 LLM | Worker LLM | 진단 LLM | Agent 간 메시지 | 단계 수 | 시간 |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for label, rlabel, m in rows:
        lines.append(f"| {label} | {rlabel} | `{m['status']}` | {m['replans']} | {m['tools']} | {m['main_llm']} | "
                     f"{m['worker_llm']} | {m['diag_llm']} | {m['messages']} | {m['stages']} | {m['ms'] / 1000:.1f}초 |")

    def avg(label, key):
        vals = [m[key] for lb, _, m in rows if lb == label]
        return sum(vals) / len(vals)
    lines += ["", "## 요청당 평균", "", "| 구성 | 재계획 | LLM 호출 (메인 + Worker + 진단) | 시간 |", "|---|---|---|---|"]
    for label, _, _ in CONFIGS:
        llm_total = avg(label, "main_llm") + avg(label, "worker_llm") + avg(label, "diag_llm")
        lines.append(f"| {label} | {avg(label, 'replans'):.2f} | {llm_total:.2f} | {avg(label, 'ms') / 1000:.1f}초 |")
    lines += ["", "## 해석", "",
              "- **재계획 횟수는 세 구성이 같다.** 재계획 조건(충족 덱 0개)과 단계(20 → 30 → 45 → 60판)는 Planner의 규칙이라 "
              "구조와 무관하다.",
              "- **정상 경로에서 Worker LLM은 0회다.** Worker는 인자를 고칠 수 있는 실패(공략 영상 결과 없음 등)에서만 "
              "LLM을 부르므로, 이 요청들에서는 켜고 끈 차이가 나지 않는다. 차이가 나는 경우는 "
              "[advanced.md](advanced.md)의 'NO_DATA 실패 시 Worker 판단'에 있다 (켬: 키워드를 고쳐 영상 3개, 끔: 건너뜀).",
              "- **진단 LLM은 이상으로 판정된 실행(상한 도달 = 과도한 재계획)에만 붙는다.** 구조 변경 전에는 "
              "실행 중 검증이 없지만, 요청 끝 판정과 진단은 로깅 Agent가 하므로 두 구조 모두에 나타난다.",
              "- **'저장해줘'는 Planner의 규칙 판단으로 LLM을 0회 부른다** (규칙으로 판단할 수 있으면 LLM 미호출).",
              "- Planner · Worker 구조는 Agent 간 메시지(작업 목록, 수행 결과, 검증 요청 · 판정)가 늘어 단계 수가 많지만, "
              "추가되는 단계는 규칙 처리라 응답 시간 차이는 작다. 대신 계획에 없던 호출이나 반복 호출을 실행 중에 잡아 "
              "작업 목록을 다시 구성할 수 있다."]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n저장: {OUT}")


if __name__ == "__main__":
    main()
