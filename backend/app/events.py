"""실행 이벤트 발행 · 구독 (F3012)

· 발행하는 쪽(메인 Agent)은 누가 구독하는지 모른다. Emitter.emit() 만 부른다.
· 구독자가 예외를 던져도 발행자와 다른 구독자에게 번지지 않는다 — 로깅이 실패해도 대화는 정상 동작한다.
· 별도의 비동기 처리는 하지 않는다 (명세 F3013: 비동기 처리 요구 없음).
"""
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

KST = timezone(timedelta(hours=9))

# 이벤트 종류
RUN_START = "run_start"          # 요청 1건 시작 (사용자 메시지)
RUN_END = "run_end"              # 요청 1건 끝 (상태, 소요 시간)
STAGE_START = "stage_start"      # 단계 진입
STAGE_END = "stage_end"          # 단계 종료 (단계 결과 요약)
TOOL_CALL = "tool_call"          # Tool 호출 요청 (입력)
TOOL_RESULT = "tool_result"      # Tool 응답 (성공 여부, 실패 코드, 소요 시간)
LLM_DECISION = "llm_decision"    # 실행 흐름을 바꾸는 LLM 판단과 그 이유
LLM_CALL = "llm_call"            # 흐름을 바꾸지 않는 LLM 호출 (응답 문장 생성 등)
REPLAN = "replan"                # 재계획 (사유, 바꾼 내용)
REUSE = "reuse"                  # 이미 확보한 Tool 결과 재사용
RULE_DECISION = "rule_decision"  # LLM 없이 규칙으로 내린 판단 (Planner가 LLM을 부르지 않은 경우)
# Planner · Worker 구조 (F3021) — Agent 사이의 메시지
TASK_LIST = "task_list"                      # Planner → Worker: 작업 목록 (고정 인자 표시)
TASK_RESULT = "task_result"                  # Worker → Planner: 작업 수행 결과
WORKER_DECISION = "worker_decision"          # Worker의 실패 대응 판단 (llm 여부 포함)
PLAN_CHANGE_REQUEST = "plan_change_request"  # Worker → Planner: 스스로 해결하지 못한 실패
VERIFY_REQUEST = "verify_request"            # 메인 Agent → 로깅 Agent: 직전 구간 검증 요청
VERIFICATION = "verification"                # 메인 Agent가 읽은 로깅 Agent의 판정


@dataclass
class Event:
    session_id: str
    run_id: str
    seq: int
    type: str
    stage: str | None
    data: dict = field(default_factory=dict)
    ts: str = field(default_factory=lambda: datetime.now(KST).isoformat(timespec="milliseconds"))

    def to_dict(self) -> dict:
        return asdict(self)


class EventBus:
    def __init__(self):
        self._subscribers: list[Callable[[Event], None]] = []

    def subscribe(self, fn: Callable[[Event], None]) -> Callable[[], None]:
        self._subscribers.append(fn)

        def unsubscribe():
            if fn in self._subscribers:
                self._subscribers.remove(fn)
        return unsubscribe

    def publish(self, event: Event) -> None:
        for fn in list(self._subscribers):
            try:
                fn(event)
            except Exception:
                pass            # 구독자 실패는 발행자에게 전파하지 않는다

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)


bus = EventBus()


class Emitter:
    """요청 1건(run) 동안 쓰는 발행기. 세션 식별자와 순번을 모든 이벤트에 붙인다."""

    def __init__(self, session_id: str, run_id: str, target: EventBus = bus):
        self.session_id = session_id
        self.run_id = run_id
        self._bus = target
        self._seq = 0
        self._lock = threading.Lock()     # 매치 상세를 동시에 조회할 때도 순번이 꼬이지 않게

    def emit(self, type_: str, stage: str | None = None, **data) -> None:
        with self._lock:
            self._seq += 1
            self._bus.publish(Event(self.session_id, self.run_id, self._seq, type_, stage, data))

    def stage_start(self, stage: str, **data):
        self.emit(STAGE_START, stage, **data)

    def stage_end(self, stage: str, **data):
        self.emit(STAGE_END, stage, **data)
