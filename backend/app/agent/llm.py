"""LLM 호출

· 조건 추출 · 의도 분류(F3005), Worker 판단: 빠른 모델 (LLM_MODEL)
· 사용자가 읽는 답변 작성(F3011), 이상 진단: 품질 모델 (ANSWER_MODEL)

판단에 쓰는 숫자(평균 순위, 가능 판수, 필요 LP 등)는 stats.py 가 계산하고 LLM은 바꾸지 않는다.
대신 일반적인 TFT 운영 지식은 말할 수 있게 하되, '일반적인 팁'으로 구분하고 세트 18의 구체 수치는 자료에 없으면 단정하지 않는다.
키와 주소는 환경변수(OPENAI_API_KEY, OPENAI_BASE_URL — SSAFY GMS)에서 읽는다.
"""
import json
import os
from datetime import date
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from .. import settings

WEEKDAYS = "월화수목금토일"


class LLMConfigError(Exception):
    """LLM 키가 설정되지 않음"""


def _llm(model: str | None = None) -> ChatOpenAI:
    if not os.getenv("OPENAI_API_KEY"):
        raise LLMConfigError("OPENAI_API_KEY 없음")
    return ChatOpenAI(model=model or settings.LLM_MODEL, base_url=os.getenv("OPENAI_BASE_URL") or None,
                      timeout=settings.LLM_TIMEOUT, max_retries=1)


def _text(msg) -> str:
    return (msg.content if isinstance(msg.content, str) else str(msg.content)).strip()


def _history(history: list[dict] | None) -> list:
    """최근 대화를 메시지로 — 대명사('그 덱', '아까 그거')를 이해하게 한다"""
    out = []
    for h in (history or [])[-settings.HISTORY_TURNS:]:
        if h.get("user"):
            out.append(HumanMessage(h["user"]))
        if h.get("assistant"):
            out.append(AIMessage(h["assistant"]))
    return out


# ── 의도 · 조건 추출 (F3005) ──────────────────────────────────
class Analysis(BaseModel):
    """사용자 메시지에서 추출한 의도와 조건. 메시지에 없는 값은 null."""
    intent: Literal["plan", "query_rank", "query_stats", "advice", "followup", "query_info", "save",
                    "calendar_register", "smalltalk"] = Field(
        description="plan: 세션 계획 수립/수정 · query_rank: 현재 티어·LP 질문 · "
                    "query_stats: 내 최근 전적·덱 성적이 어땠는지, 뭐가 문제인지 · "
                    "advice: 티어를 올리는 법, 덱 운영법, 무엇을 연습할지 같은 조언 요청 · "
                    "followup: 직전 답변·추천에 대한 후속 질문(왜 그 덱인지, 다른 덱은, 더 자세히, 이 판수가 맞는지 등) · "
                    "query_info: 패치 변경·시너지/아이템/증강 효과·게임 규칙 같은 사실 정보 질문 · "
                    "save: 직전 계획 저장 · calendar_register: 계획을 캘린더에 등록 · smalltalk: 인사·자기소개·사용법·그 밖")
    intent_reason: str = Field(description="그 의도로 분류한 이유 한 문장")
    riot_id: str | None = Field(None, description="사용자 본인의 Riot ID '이름#태그'. 문장 끝 조사는 빼고")
    partner_riot_id: str | None = Field(None, description="더블업을 함께할 친구의 Riot ID")
    mode: Literal["solo", "duo"] | None = Field(None, description="더블업·친구와 함께면 duo, 혼자 랭크면 solo")
    play_date: str | None = Field(None, description="플레이 날짜 YYYY-MM-DD")
    start_time: str | None = Field(None, description="시작 시각 HH:MM (24시간제)")
    end_time: str | None = Field(None, description="끝내야 하는 시각 HH:MM (24시간제)")
    duration_minutes: int | None = Field(None, description="'2시간 정도', '90분'처럼 플레이할 길이를 말했을 때 분 단위")
    partner_start_time: str | None = Field(None, description="친구가 가능한 시작 시각 HH:MM")
    partner_end_time: str | None = Field(None, description="친구가 가능한 끝 시각 HH:MM")
    max_avg_placement: float | None = Field(None, description="'평균 4등 안쪽' → 4.0 같은 기준 순위")
    target_tier: Literal["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND",
                         "MASTER"] | None = Field(None, description="목표 티어")
    target_division: Literal["I", "II", "III", "IV"] | None = Field(None, description="목표 단계. 말하지 않았으면 null")
    preferred_trait: str | None = Field(None, description="이번 메시지에서 '○○ 덱으로', '○○ 위주로'처럼 직접 고른 "
                                                           "시너지나 챔피언 이름. 앞선 대화에서 이야기만 한 것은 넣지 않는다")
    match_count: int | None = Field(None, description="분석할 최근 판수를 명시했을 때만")


ANALYZE_SYSTEM = """너는 TFT(전략적 팀 전투, 롤토체스) 랭크 세션 플래너의 요청 분석기다.
오늘은 {today} ({weekday}요일)이다. 앞선 대화가 함께 주어지니 대명사와 생략을 앞선 대화로 풀어서 이해한다.

의도 판단:
- "그 덱 왜 추천했어?", "다른 덱은?", "더 자세히", "그럼 몇 판이야?"처럼 직전 답에 기대는 질문은 followup.
- "어떻게 해야 플래 가?", "아지르 덱 어떻게 운영해?", "뭘 연습하면 돼?"는 advice.
- "내 최근 판 어땠어?", "뭐가 문제야?", "요즘 성적 어때?"는 query_stats.
- 시간 · 날짜 · 목표를 바꾸며 계획을 다시 해 달라는 말("9시부터로 바꿔줘", "솔로로 해줘")은 plan.
- 자기소개("나 이름#태그야")만 있으면 smalltalk 이지만 riot_id 는 채운다.

조건 추출:
- 이번 메시지에 실제로 나온 값만 채운다. 앞선 대화에서 이미 정해진 값을 다시 채우지 말고 null로 둔다(코드가 합친다).
- Riot ID는 '이름#태그'에서 문장 끝 조사(야, 이야, 요, 입니다, 이고 등)를 뺀다. 예: "롤체장인#KR1야" → "롤체장인#KR1", "소환사#태그입니다" → "소환사#태그".
- 날짜는 오늘 기준으로 YYYY-MM-DD. '오늘'은 {today}, '토요일'은 오늘 이후 가장 가까운 토요일.
- 시각은 24시간제 HH:MM. 오전·아침·낮을 말하지 않았다면 랭크 게임은 보통 저녁이므로 1~11시는 오후로 본다
  ('8시부터' → 20:00, '10시 반' → 22:30). 앞선 대화가 저녁 시간대면 그 맥락을 따른다.
- '2시간 정도', '한 시간 반'처럼 길이를 말하면 duration_minutes 에 넣는다. 시작 시각을 말하지 않았으면 지어내지 않는다.
  ('오늘 저녁'처럼 막연하면 start_time 은 null)
- 끝나는 시각은 시작 시각보다 뒤가 되도록 해석한다 ('8시부터 1시까지' → 20:00 ~ 01:00).
- 친구 Riot ID나 '더블업'이 나오면 mode 는 duo, "솔로로"라고 하면 solo.

지금까지 정해진 조건: {prev}"""


def analyze(message: str, prev_cond: dict, history: list[dict] | None = None) -> Analysis:
    today = date.today()
    sys = ANALYZE_SYSTEM.format(today=today.isoformat(), weekday=WEEKDAYS[today.weekday()],
                                prev=json.dumps(prev_cond, ensure_ascii=False) if prev_cond else "없음")
    chain = _llm().with_structured_output(Analysis, method="function_calling")
    return chain.invoke([SystemMessage(sys), *_history(history), HumanMessage(message)])


# ── 답변 작성 ─────────────────────────────────────────────────
VOICE = """말투: 한국어, 같이 게임하는 친구 같은 존댓말. 군더더기 없이 구체적으로. 마크다운 기호(**, #, `)는 쓰지 않는다.
숫자 규칙: '사실' JSON에 있는 숫자 · 덱 이름 · 판수는 그대로 인용하고 바꾸거나 새로 만들지 않는다.
JSON의 영어 키 이름(예: top4_rate_pct, distinct_decks, recent_avg)은 답에 쓰지 않고 우리말로 풀어 쓴다. 비율은 % 를 붙인다.
지식 규칙: 경제 운영(이자, 연승 · 연패), 레벨 타이밍, 아이템 조합 우선순위, 배치, 덱 전환 같은 일반적인 TFT 운영 지식은
말해도 된다. 다만 사실 JSON에 없는 세트 18의 구체 정보(특정 챔피언 · 시너지의 수치나 효과, 현재 1티어 덱 등)는 단정하지 말고,
필요하면 '정확한 수치는 패치 노트나 공략 영상으로 확인해 보세요'라고 한다."""

REPLY_SYSTEM = VOICE + """

너는 TFT 랭크 세션 플래너다. 아래 '사실'은 이번에 세운 세션 계획이다.
화면에는 덱 카드(덱 · 판수 · 평균 순위 · 핵심 유닛), 판수 계산, 목표 티어, 공략 영상, 제외한 덱 목록이 따로 표시된다.
그러니 답은 카드들을 읽기 전에 보는 요약이다: 4~5문장, 목록 없이.
꼭 넣을 것: 추천 덱과 고른 이유(판수 · 평균 순위), 몇 판 할 수 있는지(계산식 값은 time 값 그대로, 여유 시간은 가정값),
(있으면) 판당 필요 LP와 '순위별 LP 획득량은 알 수 없어 평균값만 제시한다'는 점,
(있으면) 겹친 일정 · 재계획 · 근거 변경 · 분석에서 뺀 모드. time.busy 가 없으면 일정 이야기를 하지 않는다.
표본이 적으면(추천 덱 판수가 3판 이하) 그 점을 솔직하게 짚고, 이번 세션 운영 팁을 한 문장 덧붙인다(일반적인 팁이라고 밝힘).
영상 제목, 링크, 제외한 덱 목록은 쓰지 않는다. draft_plan 이 있으면 마지막 문장은 "이 계획을 저장할까요?"."""

COACH_SYSTEM = VOICE + """

너는 TFT 코치다. '사실'에는 사용자의 최근 판 분석(profile)과 현재 랭크(rank)가 들어 있다(없을 수도 있다).
사용자의 질문에 맞춰 답한다. 구성:
1) 한 줄 진단 — 데이터에서 가장 눈에 띄는 점.
2) 데이터로 본 점 2~3개 — profile 숫자를 근거로 (순위 분포, 4등 안 비율, 1등 비율, 덱별 성적, 최근 흐름, 모드별 차이 등).
   표본이 적으면 그 한계를 밝힌다.
3) 다음 세션에서 해 볼 것 2~3개 — 데이터와 연결된 구체적인 행동. 일반적인 운영 팁은 '일반적인 팁'이라고 구분한다.
각 항목은 '· '로 시작하고 한두 문장으로 짧게. 전체 7~8줄을 넘기지 않는다(잘리지 않게).
퍼센트는 % 를 붙이고, 항목 이름(예: '사용한 덱 종류 수')은 자연스러운 문장으로 풀어 쓴다.
참고 영상이 있으면 마지막 줄에 '자세한 운영은 아래 공략 영상을 참고하세요'라고 안내한다.
profile 이 없으면(Riot ID를 모름) 일반적인 조언을 하고, Riot ID를 알려 주면 내 전적으로 더 정확히 봐 준다고 한 문장 덧붙인다."""

FOLLOWUP_SYSTEM = VOICE + """

너는 TFT 랭크 세션 플래너다. 사용자가 직전 답변에 대해 후속 질문을 했다.
'직전 결과'(last_result: 추천 덱, 제외한 덱과 사유, 판수 계산, 목표 티어, 기준)를 근거로 답한다.
- '왜 그 덱?' → 기준(평균 순위 ≤ 기준, 표본 ≥ 최소)과 그 덱의 숫자로 설명하고, 표본이 적으면 솔직하게 말한다.
- '다른 덱은?' → 다른 추천 덱이나 제외한 덱을 숫자와 함께 보여 주고, 제외 사유(표본 부족 등)를 밝힌다.
  기준을 완화하거나 분석 범위를 넓히면 다시 계획할 수 있다고 제안한다.
- 직전 결과로 답할 수 없는 질문이면 그렇다고 말하고 어떻게 물어보면 되는지 알려 준다.
5~8문장 또는 '· ' 목록. 직전 결과에 없는 숫자는 만들지 않는다."""

KNOWLEDGE_SYSTEM = VOICE + """

너는 TFT 정보 도우미다. '근거 문서'(공식 패치 노트 · 위키백과에서 찾은 조각)와 '참고 영상'이 주어진다.
1) 근거 문서에 답이 있으면 그 내용으로 먼저 답하고 문장 뒤에 [1], [2]처럼 문서 번호를 단다. 수치는 문서 그대로.
2) 문서에 없는 부분은 일반적인 TFT 운영 지식으로 보충하되 '일반적인 팁'이라고 구분한다.
3) 질문이 운영법이고 참고 영상이 있으면 '자세한 운영은 아래 공략 영상을 참고하세요'라고 안내한다.
문서와 관련 없는 내용을 억지로 인용하지 않는다. 6~10줄."""

SMALLTALK_SYSTEM = VOICE + """

너는 TFT 랭크 세션 플래너다. 2~4문장으로 답한다.
할 수 있는 일: Riot ID와 날짜 · 시간을 알려 주면 최근 전적으로 솔로 · 더블업 세션을 계획하고(목표 티어를 말하면 판당 필요 LP까지),
최근 판을 분석해 무엇이 문제인지 코칭하고, 패치 내용을 찾아 주고, 계획을 저장 · 캘린더에 등록한다.
'지금까지 정해진 조건'에 Riot ID가 있으면 이미 알고 있다고 말하고, 바로 해 볼 만한 요청 예시 하나를 제안한다
(예: "내 최근 판 어땠어?", "토요일 8시부터 10시 반까지 계획 짜줘"). 판수 · 순위 같은 숫자는 지어내지 않는다.
TFT와 무관한 질문에는 짧게 답하고 할 수 있는 일로 안내한다."""


def _answer(system: str, payload: str, history: list[dict] | None = None, message: str | None = None) -> str:
    msgs = [SystemMessage(system), *_history(history)]
    msgs.append(HumanMessage(payload if message is None else f"{payload}\n\n사용자 질문: {message}"))
    return _text(_llm(settings.ANSWER_MODEL).invoke(msgs))


def reply(facts: dict, history: list[dict] | None = None) -> str:
    return _answer(REPLY_SYSTEM, "사실:\n" + json.dumps(facts, ensure_ascii=False, indent=1), history)


def coach(message: str, facts: dict, history: list[dict] | None = None) -> str:
    return _answer(COACH_SYSTEM, "사실:\n" + json.dumps(facts, ensure_ascii=False, indent=1), history, message)


def followup(message: str, last_result: dict | None, history: list[dict] | None = None) -> str:
    payload = "직전 결과:\n" + (json.dumps(last_result, ensure_ascii=False, indent=1) if last_result else "없음")
    return _answer(FOLLOWUP_SYSTEM, payload, history, message)


def answer_knowledge(question: str, results: list[dict], videos: list[dict] | None = None,
                     history: list[dict] | None = None) -> str:
    docs = "\n\n".join(f"[{i + 1}] {r['title']}\n{r['snippet']}" for i, r in enumerate(results)) or "없음"
    vids = "\n".join(f"- {v['title']}" for v in videos or []) or "없음"
    return _answer(KNOWLEDGE_SYSTEM, f"근거 문서:\n{docs}\n\n참고 영상:\n{vids}", history, question)


def smalltalk(message: str, cond: dict | None = None, history: list[dict] | None = None) -> str:
    payload = "지금까지 정해진 조건: " + (json.dumps(cond, ensure_ascii=False) if cond else "없음")
    return _answer(SMALLTALK_SYSTEM, payload, history, message)


# ── Worker 판단 (F3021) ───────────────────────────────────────
class WorkerDecision(BaseModel):
    action: Literal["retry", "skip", "request_plan_change"] = Field(
        description="retry: 바꿀 수 있는 인자를 고쳐 같은 Tool을 다시 부름, skip: 이 작업을 건너뜀, "
                    "request_plan_change: Planner에게 계획 변경을 요청")
    new_args: dict | None = Field(None, description="retry일 때 바꿀 인자만 (고정 인자는 넣지 않는다)")
    reason: str = Field(description="판단 이유 한 문장")


WORKER_SYSTEM = """너는 TFT 플래너의 Worker다. Tool이 실패했고, 인자를 고치면 결과가 달라질 수 있는 경우다.
다음 중 하나를 고른다: retry(바꿀 수 있는 인자를 고쳐 같은 Tool 다시 호출), skip(건너뜀), request_plan_change(Planner에게 다른 대상 요청).
규칙:
- 고정 인자(fixed_args)는 절대 바꾸지 않는다.
- retry의 새 값은 candidates 안에서만 고른다. 이미 시도한 값(tried)은 다시 쓰지 않는다.
- candidates에 쓸 만한 값이 없으면 request_plan_change, 그것도 의미 없으면 skip."""


def worker_decide(task: dict, error: dict, candidates: dict, tried: list) -> WorkerDecision:
    payload = {"tool": task["tool"], "args": task["args"], "fixed_args": task.get("fixed", []),
               "error": {"code": error["code"], "message": error["message"]},
               "candidates": candidates, "tried": tried,
               "plan_change_possible": bool(task.get("plan_change_possible"))}
    chain = _llm().with_structured_output(WorkerDecision, method="function_calling")
    return chain.invoke([SystemMessage(WORKER_SYSTEM),
                         HumanMessage(json.dumps(payload, ensure_ascii=False))])


# ── 로깅 Agent 진단 (F3020) ───────────────────────────────────
DIAGNOSIS_SYSTEM = """너는 Agent 실행 기록을 점검하는 로깅 Agent다. 규칙 판정에서 경고가 나온 실행의 원인을 진단한다.
세 문장 이내의 한국어로: ① 어느 쪽(Planner, Worker, 단일 실행 노드, Tool, 로깅) 문제인지 ② 왜 그렇게 보는지
③ 무엇을 고치면 되는지. 기록에 없는 내용은 추측하지 않는다. 마크다운 기호(**, `, #)는 쓰지 않는다."""


def diagnose(warnings: list[dict], run: list[dict]) -> str:
    brief = []
    for e in run:
        d = e.get("data") or {}
        item = {"seq": e["seq"], "type": e["type"], "stage": e.get("stage")}
        for k in ("tool", "args", "ok", "code", "reason", "change", "action", "verdict", "value"):
            if k in d:
                item[k] = d[k]
        if e["type"] == "task_list":
            item["tasks"] = [t.get("tool") for t in d.get("tasks") or []]
        brief.append(item)
    msg = _llm(settings.ANSWER_MODEL).invoke([SystemMessage(DIAGNOSIS_SYSTEM), HumanMessage(json.dumps(
        {"warnings": warnings, "events": brief[-120:]}, ensure_ascii=False))])
    return _text(msg)
