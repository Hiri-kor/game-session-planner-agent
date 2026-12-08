"""메인 Agent 상태 — 단계 사이에 전달하는 값"""
from typing import TypedDict


class AgentState(TypedDict, total=False):
    # 입력
    session_id: str
    message: str
    memory: dict            # 대화 맥락 (memory.py)

    # 분석
    intent: str             # plan / query_rank / query_stats / save / smalltalk / error
    intent_reason: str
    cond: dict              # 합친 조건
    changed: list           # 이번 요청에서 바뀐 조건
    missing: list           # 부족해서 되물어야 할 조건

    # 계획 · 재계획
    plan_steps: list        # [{tool, why}]
    step_idx: int           # 재계획 횟수 (= 재계획 단계 인덱스)
    count: int              # 분석할 최근 매치 수
    duo_level: int | None   # 더블업 근거 단계 1~3
    replans: list           # [{attempt, reason, change}]

    # 실행 결과
    data: dict              # puuid, 매치 ID 목록, 랭크 등
    details: dict           # { match_id: {queue_id, set_number, players{puuid: player}} } — 재계획 때 재사용
    failures: list          # [{tool, code, ...}]
    fatal: dict | None      # 더 진행할 수 없는 실패

    # Planner · Worker 구조 (F3021)
    rebuilds: int           # 검증 이상으로 작업 목록을 다시 구성한 횟수
    checkpoints: int        # 로깅 Agent 검증 요청 횟수
    verification: dict | None  # 직전 검증 판정

    # 판단 · 응답
    verdict: str            # ok / replan / limit / exhausted / infeasible / fail
    result: dict
    reply: str
    status: str             # ok / ask / saved / limit / infeasible / config / error
    draft_plan: dict | None
    saved: dict | None
