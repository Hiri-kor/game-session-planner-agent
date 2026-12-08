"""검증용 스크린샷 촬영 — docs/screenshots/ 에 저장한다 (명세 4장 '캡처 첨부')

준비: 백엔드(8000)와 화면 서버(5500)를 먼저 켠다 (README '실행').
실행 (프로젝트 루트에서):
    .venv/Scripts/python scripts/take_screenshots.py --riot-id "이름#태그"          # LLM 없이 찍을 수 있는 화면
    .venv/Scripts/python scripts/take_screenshots.py --riot-id "이름#태그" --llm    # 대화 결과 화면까지 (GMS 토큰 사용)
    .venv/Scripts/python scripts/take_screenshots.py --riot-id "이름#태그" --only 09

· Edge 헤드리스로 찍는다. 화면에 보이는 Riot ID는 '플레이어#****'로 가린다.
· 촬영용 임시 페이지(frontend/_shot.html, _w.html)는 끝나면 지운다.
· 목록과 설명은 docs/screenshots/README.md 와 맞춘다.
"""
import argparse
import html
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

OUT = ROOT / "docs" / "screenshots"
FRONT = ROOT / "frontend"
APP = "http://localhost:5500"
EDGE_PATHS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]

HOOK = r"""<script src="app.js"></script>
<script>
// 촬영용 임시 훅 — take_screenshots.py 가 만들고 지운다
const P = new URLSearchParams(location.search);
const MASK = __MASK__;
function maskAll() {
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n; while ((n = w.nextNode())) { let t = n.nodeValue; for (const [a, b] of MASK) t = t.split(a).join(b); if (t !== n.nodeValue) n.nodeValue = t; }
  document.querySelectorAll("input").forEach((i) => { let v = i.value; for (const [a, b] of MASK) v = v.split(a).join(b); if (v !== i.value) i.value = v; });
}
setInterval(maskAll, 200);
setTimeout(() => {
  if (P.get("tab")) document.querySelector(`[data-tab=${P.get("tab")}]`).click();
  if (P.get("q")) send(P.get("q"));
  setTimeout(() => {
    if (P.get("edit")) document.querySelector(".plan .edit")?.click();
    const lq = P.get("log");
    if (lq) [...document.querySelectorAll(".log-item")].find((b) => b.textContent.includes(lq))?.click();
  }, 2500);
  // 답이 도착하면 펼친다
  const open = setInterval(() => {
    if (P.get("trace")) document.querySelectorAll("details.trace").forEach((d) => (d.open = true));
    if (P.get("excluded")) document.querySelectorAll("details.excluded").forEach((d) => (d.open = true));
    if (P.get("trace") && document.querySelector(".timeline")) {
      document.querySelector("details.trace")?.scrollIntoView();
      clearInterval(open);
    }
  }, 500);
}, 1500);
</script>"""


def shots(me: str) -> list[dict]:
    plan_q = f"{me} 토요일 8시부터 10시 반까지 평균 4등 안쪽 덱으로 계획 짜줘. 목표는 플래티넘"
    s = lambda q: quote(q)     # noqa: E731
    return [
        {"name": "01_tool_catalog.png", "page": "tools", "size": "1100,1080", "wait": 5000,
         "what": "4.1 등록한 Tool 목록과 정상 · 실패 호출 (python -m app.tools)"},
        {"name": "02_langgraph_graph.png", "page": "graph", "size": "1500,1150", "wait": 20000,
         "what": "4.2 LangGraph 그래프 — 구조 변경 전(single) · 후(planner_worker)"},
        {"name": "03_fastapi_docs.png", "url": "http://localhost:8000/docs", "size": "1280,1500", "wait": 20000,
         "what": "4.5 대화 · 계획 · 로그 · 캘린더 API가 서로 다른 경로 (FastAPI 문서)"},
        {"name": "04_intro.png", "url": "/_shot.html", "size": "1280,900", "wait": 20000,
         "what": "4.5 시작 화면 (상점 장식, 예시 요청)"},
        {"name": "05_plans.png", "url": "/_shot.html?tab=plans", "size": "1280,560", "wait": 20000,
         "what": "4.4 세션 계획 목록 — 핵심 값 · 생성 일시, 모드 아이콘 · 시너지 배지"},
        {"name": "06_plan_edit.png", "url": "/_shot.html?tab=plans&edit=1", "size": "1280,780", "wait": 20000,
         "what": "4.4 계획 수정 화면"},
        {"name": "07_logs_evaluation.png", "url": f"/_shot.html?tab=logs&log={s('재계획 3회')}", "size": "1280,1900",
         "wait": 25000, "what": "4.3 · 4.6 실행 기록 — 단계 · Tool 이력, 재계획 지점, 로깅 Agent 이상 판정과 LLM 진단"},
        {"name": "08_error_llm_token.png", "llm_down_only": True, "url": f"/_shot.html?q={s('토요일 8시부터 10시 반까지 계획 짜줘')}",
         "size": "1280,720", "wait": 25000, "what": "4.5 LLM(GMS) 키 · 토큰 문제 안내 (설정 오류 배너)"},
        # ── LLM이 필요한 화면 (--llm) ──
        {"name": "09_chat_plan_result.png", "llm": True, "url": f"/_shot.html?q={s(plan_q)}&excluded=1",
         "size": "1280,1900", "wait": 120000, "what": "4.2 · 4.5 세션 계획 결과 — 덱 카드, 판수 계산, 목표 티어, 공략 영상, 제외 사유"},
        {"name": "10_chat_trace_replan.png", "llm": True, "url": f"/_shot.html?q={s(plan_q)}&trace=1",
         "size": "1280,2200", "wait": 120000, "what": "4.5 답변 아래 실행 단계 · Tool 호출 이력 (재계획 지점은 꽃잎색)"},
        {"name": "11_chat_coaching.png", "llm": True, "url": f"/_shot.html?q={s(me + ' 내 최근 판 어땠어? 뭐가 문제야?')}",
         "size": "1280,1300", "wait": 120000, "what": "전적 분석 · 코칭 답변"},
        {"name": "12_chat_knowledge.png", "llm": True, "url": f"/_shot.html?q={s('이번 패치에서 재조합기 바뀐 거 알려줘')}",
         "size": "1280,1100", "wait": 90000, "what": "4.6 F3022 RAG — 근거 문서 인용과 출처"},
        {"name": "13_chat_processing.png", "llm": True, "url": f"/_shot.html?q={s(plan_q)}",
         "size": "1280,600", "wait": 4500, "what": "4.5 처리 중 상태 표시"},
        {"name": "14_mobile.png", "llm": True, "page": "mobile", "q": plan_q, "size": "600,1900", "wait": 120000,
         "what": "휴대폰 폭(375px) 화면"},
    ]


def edge() -> str:
    for p in EDGE_PATHS:
        if Path(p).exists():
            return p
    sys.exit("Microsoft Edge를 찾지 못했습니다.")


def build_pages(tmp: Path, me: str) -> None:
    from app.agent.graph import graphs
    out = subprocess.run([sys.executable, "-m", "app.tools", "--riot-id", me], cwd=ROOT / "backend",
                         capture_output=True, text=True, encoding="utf-8").stdout
    name = me.split("#")[0]
    out = out.replace(me, "플레이어#****").replace(name, "플레이어")

    def color(line):
        e = html.escape(line)
        cls = "ok" if line.startswith("  ok") else "fail" if line.startswith("  fail") else "head" if line.startswith("[") else ""
        return f'<span class="{cls}">{e}</span>' if cls else e
    body = "\n".join(color(x) for x in out.splitlines())
    (tmp / "tools.html").write_text(f"""<!doctype html><meta charset="utf-8"><style>
body{{margin:0;background:#0c1114;font:13px/1.55 Consolas,'D2Coding',monospace;color:#d6e2dc}}
.bar{{background:#1b2428;color:#8fa3a0;padding:8px 14px;font:12px system-ui}}
pre{{margin:0;padding:14px 18px;white-space:pre-wrap}} .ok{{color:#86e0a8}} .fail{{color:#ffb3a1}} .head{{color:#e8c77f;font-weight:bold}}
</style><div class="bar">backend&gt; python -m app.tools --riot-id "플레이어#****"</div><pre>{body}</pre>""", encoding="utf-8")
    blocks = "".join(f'<section><h2>{t}</h2><pre class="mermaid">{html.escape(graphs[k].get_graph().draw_mermaid())}</pre></section>'
                     for k, t in [("single", "구조 변경 전 — single (분석 → 계획 → 실행 → 판단 → 응답)"),
                                  ("planner_worker", "구조 변경 후 — planner_worker (Planner · Worker · 로깅 Agent 검증)")])
    (tmp / "graph.html").write_text(f"""<!doctype html><meta charset="utf-8"><style>
body{{margin:0;padding:20px 28px;background:#fff;font-family:system-ui,'Malgun Gothic';color:#1d2b2e;display:flex;gap:40px;align-items:flex-start}}
section{{flex:1}} h2{{font-size:15px;margin:0 0 10px}}</style>{blocks}
<script src="https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"></script>
<script>mermaid.initialize({{startOnLoad:true,theme:"neutral"}});</script>""", encoding="utf-8")


def llm_available() -> bool:
    from app.agent import llm
    try:
        llm._llm().invoke("ping")
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--riot-id", required=True)
    ap.add_argument("--llm", action="store_true", help="LLM이 필요한 대화 결과 화면도 찍는다")
    ap.add_argument("--only", help="파일 이름 앞부분 (예: 09)")
    args = ap.parse_args()
    me = args.riot_id
    name, tag = me.split("#", 1)
    mask = [[me, "플레이어#****"], [name, "플레이어"], ["#" + tag, "#****"]]

    OUT.mkdir(parents=True, exist_ok=True)
    hook = HOOK.replace("__MASK__", str(mask).replace("'", '"'))
    index = (FRONT / "index.html").read_text(encoding="utf-8")
    (FRONT / "_shot.html").write_text(index.replace('<script src="app.js"></script>', hook), encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="tft_shots_"))
    llm_up = llm_available()
    print(f"LLM 사용 가능: {llm_up}")
    try:
        build_pages(tmp, me)
        for s in shots(me):
            if args.only and not s["name"].startswith(args.only):
                continue
            if s.get("llm") and not (args.llm and llm_up):
                print(f"건너뜀 {s['name']} — LLM 필요 (--llm, GMS 토큰)")
                continue
            if s.get("llm_down_only") and llm_up:
                print(f"건너뜀 {s['name']} — LLM이 정상이라 오류 화면이 나오지 않음")
                continue
            if s.get("page") in ("tools", "graph"):
                url = (tmp / f"{s['page']}.html").as_uri()
            elif s.get("page") == "mobile":
                (FRONT / "_w.html").write_text(
                    f'<!doctype html><body style="margin:0;background:#333"><iframe src="_shot.html?q={quote(s["q"])}" '
                    f'style="width:375px;height:1900px;border:0;display:block"></iframe>', encoding="utf-8")
                url = f"{APP}/_w.html"
            else:
                url = s["url"] if s["url"].startswith("http") else APP + s["url"]
            subprocess.run([edge(), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                            f"--window-size={s['size']}", f"--virtual-time-budget={s['wait']}",
                            f"--screenshot={OUT / s['name']}", url], capture_output=True, timeout=300)
            print(("저장 " if (OUT / s["name"]).exists() else "실패 ") + s["name"])
    finally:
        for f in ("_shot.html", "_w.html"):
            (FRONT / f).unlink(missing_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
