"""로깅 서브 Agent (F3013, F3020)

① 수집 · 저장: 메인 Agent가 발행한 이벤트를 구독해 세션 단위로 발생 순서대로 저장한다. LLM을 쓰지 않는다.
② 검증: 메인 Agent가 검증 요청(verify_request)을 발행하면 직전 구간을 규칙으로 판정해 판정 저장소에 남긴다.
   메인 Agent는 로깅 Agent를 직접 부르지 않고 판정 저장소를 읽는다 — 로깅 Agent가 꺼져 있으면 판정이 없을 뿐이다.
③ 진단: 요청이 끝났을 때(run_end) 이상으로 판정된 실행에만 LLM으로 원인을 진단한다 (백그라운드, 판정과 분리 저장).
"""
import threading

from . import evaluation, settings
from .events import RUN_END, Event, EventBus
from .stores import eval_store, log_store

VERIFY_REQUEST = "verify_request"


class LoggingAgent:
    def __init__(self):
        self._unsubscribe = None
        self.received = 0
        self.failed = 0
        self._threads: list[threading.Thread] = []

    # ── ① 수집 · 저장 ──
    def on_event(self, event: Event) -> None:
        self.received += 1
        try:
            log_store.append(event)
        except Exception:
            self.failed += 1
            raise
        if event.type == VERIFY_REQUEST:
            self._verify(event)
        elif event.type == RUN_END:
            self._final(event)

    # ── ② 실행 중 검증 (규칙) ──
    def _verify(self, event: Event) -> None:
        run = log_store.get_run(event.run_id)
        prev = [e for e in run if e["type"] == VERIFY_REQUEST and e["seq"] < event.seq]
        start = prev[-1]["seq"] if prev else 0
        segment = [e for e in run if start < e["seq"] < event.seq]
        result = evaluation.evaluate(segment, run, "checkpoint", settings.REPLAN_LIMIT)
        eval_store.save(event.session_id, event.run_id, event.data.get("checkpoint", "v?"), result)

    # ── ③ 요청 끝 판정 + 이상 실행만 LLM 진단 ──
    def _final(self, event: Event) -> None:
        run = log_store.get_run(event.run_id)
        result = evaluation.evaluate(run, run, "final", settings.REPLAN_LIMIT)
        diagnose = result["verdict"] == evaluation.ANOMALY and settings.DIAGNOSIS_ENABLED
        eval_id = eval_store.save(event.session_id, event.run_id, "final", result,
                                  "pending" if diagnose else "none")
        if diagnose:
            t = threading.Thread(target=self._diagnose, args=(eval_id, result, run), daemon=True)
            self._threads.append(t)
            t.start()

    @staticmethod
    def _diagnose(eval_id: int, result: dict, run: list[dict]) -> None:
        try:
            from .agent import llm
            text = llm.diagnose(result["warnings"], run)
            eval_store.set_diagnosis(eval_id, text, "done")
        except Exception:
            eval_store.set_diagnosis(eval_id, None, "failed")   # 진단이 실패해도 판정과 로그는 남는다

    def wait_diagnoses(self, timeout: float = 60) -> None:
        for t in list(self._threads):
            t.join(timeout)
        self._threads = [t for t in self._threads if t.is_alive()]

    def start(self, bus: EventBus) -> None:
        if self._unsubscribe is None:
            self._unsubscribe = bus.subscribe(self.on_event)

    def stop(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None

    @property
    def running(self) -> bool:
        return self._unsubscribe is not None


logging_agent = LoggingAgent()
