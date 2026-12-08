"""요청 · 응답 형식 (F3017). 라우터가 가져다 쓴다."""
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"


# ── 대화 ──────────────────────────────────────────────────────
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    session_id: str | None = Field(None, description="이어지는 대화면 이전 응답의 session_id")
    arch: Literal["planner_worker", "single"] | None = Field(None, description="구조 비교용. 비우면 서버 설정")
    worker_llm: bool | None = Field(None, description="Worker LLM 판단 켜기. 비우면 서버 설정")


class TraceEvent(BaseModel):
    seq: int
    ts: str
    type: str
    stage: str | None
    data: dict[str, Any]


class ChatOut(BaseModel):
    session_id: str
    run_id: str
    arch: str = Field(description="실행한 메인 Agent 구조 (planner_worker / single)")
    reply: str
    status: Literal["ok", "ask", "saved", "limit", "infeasible", "config", "error"]
    intent: str | None
    result: dict[str, Any] | None = Field(None, description="판단 근거 (추천·제외 덱, 시간 계산, LP, 영상)")
    draft_plan: dict[str, Any] | None = Field(None, description="저장할 수 있는 계획 초안")
    saved: dict[str, Any] | None = Field(None, description="'저장해줘'로 저장된 계획과 겹치는 계획")
    trace: list[TraceEvent] = Field(description="이번 요청의 실행 단계 · Tool 호출 이력 (실행 순서)")
    elapsed_ms: int


# ── 계획 ──────────────────────────────────────────────────────
class PlanIn(BaseModel):
    mode: Literal["solo", "duo"] = "solo"
    play_date: date
    start_time: str = Field(pattern=TIME_PATTERN, examples=["20:00"])
    end_time: str = Field(pattern=TIME_PATTERN, examples=["22:30"])
    riot_id: str = Field(min_length=3, examples=["이름#KR1"])
    partner_riot_id: str | None = None
    decks: list[str] = Field(default_factory=list)
    estimated_games: int | None = Field(None, ge=0)
    lp_per_game_needed: int | None = None
    memo: str | None = Field(None, max_length=200)

    @field_validator("riot_id", "partner_riot_id")
    @classmethod
    def _riot_id(cls, v):
        if v is not None and "#" not in v:
            raise ValueError("Riot ID는 '이름#태그' 형식이어야 합니다.")
        return v

    def to_store(self) -> dict:
        d = self.model_dump()
        d["play_date"] = self.play_date.isoformat()
        return d


class PlanOut(BaseModel):
    plan_id: int
    mode: str
    play_date: str
    start_time: str
    end_time: str
    riot_id: str
    partner_riot_id: str | None
    decks: list[str]
    estimated_games: int | None
    lp_per_game_needed: int | None
    memo: str | None
    created_at: str
    updated_at: str


class PlanSaved(BaseModel):
    plan: PlanOut
    overlaps: list[PlanOut] = Field(description="같은 날짜에 시간이 겹치는 계획 (저장은 막지 않음)")


# ── 실행 로그 ─────────────────────────────────────────────────
class LogSession(BaseModel):
    session_id: str
    started_at: str
    last_at: str
    event_count: int
    run_count: int
    replan_count: int
    tool_call_count: int
    first_message: str | None


class Evaluation(BaseModel):
    id: int
    session_id: str
    run_id: str
    checkpoint: str = Field(description="v1, v2… 실행 중 검증 / final 요청 끝")
    verdict: Literal["normal", "anomaly", "undeterminable"]
    warnings: list[dict[str, Any]] = Field(description="판정 근거 (규칙)")
    reason: str | None
    stats: dict[str, Any] | None
    diagnosis: str | None = Field(description="LLM 원인 진단 — 판정과 분리, 이상 실행에만")
    diagnosis_status: Literal["none", "pending", "done", "failed"]
    created_at: str


class CalendarEventIn(BaseModel):
    play_date: date
    start_time: str = Field(pattern=TIME_PATTERN)
    end_time: str = Field(pattern=TIME_PATTERN)
    title: str = Field(min_length=1, max_length=100)


class CalendarEventOut(BaseModel):
    event_id: int | str
    play_date: str
    start_time: str
    end_time: str
    title: str
    plan_id: int | None


class LogEvent(BaseModel):
    id: int
    session_id: str
    run_id: str
    seq: int
    ts: str
    type: str
    stage: str | None
    data: dict[str, Any]
