"""실행 설정 — 판정 기준값과 상한. 판단에 쓰는 수치는 모두 여기 모은다.

아래 '판정 기준값'은 2026-11-20에 확정했다. 대표 시나리오 검증이 모두 이 값으로 실행됐다 (docs/03_Agent_설계.md 참고).
"""
import os

from .tools import config as _tool_config  # noqa: F401  (.env 로딩)

# ── 판정 기준값 (F3008) ───────────────────────────────────────
DEFAULT_MAX_AVG_PLACEMENT = 4.0   # 기준 순위: 덱 평균 순위가 이 값 이하여야 추천
MIN_SAMPLES = 2                   # 덱별 최소 표본 수: 미만이면 '표본 부족'으로 판단하지 않음
BUFFER_MIN = 5                    # 판 사이 여유 시간(분): 대기열·로비 — API로 확인할 수 없는 가정값

# ── 재계획 (F3009, NF3004) ────────────────────────────────────
REPLAN_LIMIT = 3
# 재계획 단계: (더블업 근거 단계, 분석할 매치 수). 인덱스가 곧 재계획 횟수다.
SOLO_STEPS = [(None, 20), (None, 30), (None, 45), (None, 60)]
DUO_STEPS = [(1, 20), (2, 20), (3, 20), (3, 40)]
DUO_LEVEL_LABEL = {1: "두 사람이 같은 팀으로 한 더블업 판",
                   2: "각자의 더블업 판",
                   3: "각자의 솔로 판 (랭크 + 일반)"}

# ── 게임 모드 ─────────────────────────────────────────────────
QUEUE_NAMES = {1100: "랭크", 1090: "일반", 1160: "더블업", 1130: "초고속", 1230: "배불뚝이(종료)"}
SOLO_QUEUES = {1100, 1090}
DUO_QUEUES = {1160}

# ── LLM ───────────────────────────────────────────────────────
LLM_MODEL = os.getenv("OPENAI_MODEL") or "gpt-5.4"        # 조건 추출 · 의도 분류 · Worker 판단 (빠른 모델)
ANSWER_MODEL = os.getenv("ANSWER_MODEL") or "gpt-5.5"           # 사용자가 읽는 답변 작성 (품질 우선)
HISTORY_TURNS = 6                                                # LLM에 넘기는 최근 대화 턴 수
PROFILE_MATCHES = 30                                             # 전적 분석 · 코칭에 쓰는 최근 판수
LLM_TIMEOUT = 40

# ── 로깅 Agent ────────────────────────────────────────────────
# off 로 두면 로깅 Agent를 연결하지 않는다 — 메인 Agent가 구독자 없이도 동작하는지 확인용 (검증 4.3)
LOGGING_AGENT_ENABLED = os.getenv("LOGGING_AGENT", "on").lower() != "off"
DIAGNOSIS_ENABLED = os.getenv("DIAGNOSIS", "on").lower() != "off"   # 이상 판정 실행의 LLM 원인 진단 (F3020)

# ── 메인 Agent 구조 (F3021) ───────────────────────────────────
# planner_worker: Planner · Worker 분리 + 로깅 Agent 검증 / single: 구조 변경 전 (단일 실행 노드)
AGENT_ARCH = os.getenv("AGENT_ARCH", "planner_worker")
WORKER_LLM = os.getenv("WORKER_LLM", "on").lower() != "off"         # Worker의 실패 대응 LLM 판단
WORKER_RETRY_LIMIT = 2                                               # Worker가 같은 Tool을 다시 부르는 상한
REBUILD_LIMIT = 1                                                    # 검증 이상 시 Planner 작업 목록 재구성 상한
# 시험용 결함 주입 — 검증 4.6에서 이상 징후를 일부러 만들 때만 쓴다 (duplicate_call / unplanned_call)
FAULT_INJECTION = os.getenv("FAULT_INJECTION", "")

# ── RAG (F3022) ───────────────────────────────────────────────
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")
RAG_TOP_K = 4

# ── 캘린더 (F3023) ────────────────────────────────────────────
CALENDAR_BACKEND = os.getenv("CALENDAR_BACKEND", "local")          # local / google
