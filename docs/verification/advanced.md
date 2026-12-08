# 심화 기능 검증 결과

> `scripts/verify_advanced.py`로 2026-11-18 14:26에 실행. 구조: Planner · Worker

## F3020 로깅 Agent 이상 징후 판단

| 경우 | 만드는 방법 | 실행 중 판정 | 요청 끝 판정 | LLM 진단 |
| --- | --- | --- | --- | --- |
| 반복 호출 | 결함 주입 duplicate_call | v1 anomaly, v2 normal, v3 normal | anomaly — get_recent_matches이(가) 같은 입력으로 2번 호출됨 | Worker 문제입니다. 계획에는 get_recent_matches가 한 번만 있었는데 work 단계에서 같은 riot_id와 count=20으로 연속 두 번 호출했고 두 호출 모두 성공해 재시도 사유가 기록되지 않았습니다. Worker에서 동일 입력 호출 중복 방지, 결과 캐시 재사용, 재시도 시 사유 로깅을 고치면 됩니다. |
| 계획에 없던 호출 | 결함 주입 unplanned_call | v1 anomaly, v2 normal, v3 normal | anomaly — 계획에 없던 get_rank이(가) 1번 호출됨 | Worker 문제입니다. 계획 단계의 작업 목록에는 get_recent_matches, get_match_detail, list_schedule만 있었는데 work 단계에서 get_rank가 1번 호출되어 경고가 발생했습니다. Worker가 계획된 작업 목록에 없는 도구를 호출하지 않도록 실행 전 계획 대조를 강화하면 됩니다. |
| 과도한 재계획 | 평균 1등 기준 | v1 normal, v2 normal, v3 normal, v4 normal | anomaly — 재계획이 상한(3회)에 도달함 | Planner 문제입니다. Tool 호출은 모두 성공했고 검증도 normal이지만, judge에서 “기준을 넘는 덱이 없음”을 이유로 30판, 45판, 60판까지 같은 방식의 재계획을 반복해 상한에 도달했습니다. 기준 미충족 시 분석 범위 확대를 반복하지 않도록 중단 조건이나 기준 완화, 결과 없음 응답으로 전환하는 계획 규칙을 고치면 됩니다. |
| 정상 | 일반 요청 | v1 normal, v2 normal | normal — 경고 없음 | (none — 호출 안 함) |

- 이상 판정 후 Planner의 작업 목록 재구성: 로깅 Agent 이상 판정에 따른 작업 목록 재구성: get_recent_matches이(가) 같은 입력으로 2번 호출됨
- 근거 이벤트가 없을 때: `undeterminable` (근거가 되는 이벤트가 없음)
- 계획 이벤트 없이 Tool 호출만 있을 때: `undeterminable` (Tool 호출은 있지만 계획 이벤트가 없어 계획 대비 판정을 할 수 없음)
- 판정 결과는 판정 저장소(`evaluations`)에 남고, 메인 Agent의 verify 노드가 읽는다 (`GET /api/logs/{session_id}/evaluations`로도 조회).

## F3021 Planner · Worker 구조

- Planner → Worker 작업 목록 예 (고정 인자 표시): `{'id': 'recent:me', 'tool': 'get_recent_matches', 'args': {'riot_id': '플레이어#****', 'count': 20}, 'fixed': ['riot_id', 'count']}`
- 정상 경로 Worker LLM 호출: **0회**
- 치명적 실패 (Riot 키 없음): Worker 판단 `stop` · LLM=False — 치명적 실패 — LLM에 넘기지 않고 멈춤
- 필수 인자 누락 (Riot ID 없음): 상태 `ask`, Tool 호출 0회, Worker LLM 0회 — Tool 전에 되묻기

**결과 없음(NO_DATA) 실패 시 Worker의 LLM 판단** — 공략 영상 작업, 첫 키워드 '개화'

| Worker LLM | 호출 순서 (keywords · set_number) | 판단 | 결과 |
|---|---|---|---|
| 켬 | ['개화']·18 → ['아지르']·18 | retry(LLM) | 영상 3개 |
| 끔 | ['개화']·18 | skip(규칙) | 영상 0개 |

- 고정 인자 `set_number`는 재시도에서도 바뀌지 않는다. 재시도 상한 2회, 넘으면 Planner에게 계획 변경 요청 → 다음 추천 덱으로 새 작업.

**Worker의 계획 변경 요청 → Planner 반영** — 첫 추천 덱의 키워드가 모두 결과 없음인 경우

```text
Planner → Worker 작업 목록 (보조 정보): [['없는유닛가나']]
  Worker 호출 ['없는유닛가나']
  Worker 판단 retry (LLM)
  Worker 호출 ['없는시너지다라']
  Worker 판단 retry (LLM)
  Worker 호출 ['없는시너지마바']
  Worker 판단 request_plan_change (규칙)
  Worker → Planner 계획 변경 요청: 재시도 상한 도달
Planner → Worker 작업 목록 (Worker 계획 변경 요청 반영 — 다음 추천 덱): [['아지르']]
  Worker 호출 ['아지르']
결과: 영상 3개
```
- 구조 변경 전후 비교: [architecture_comparison.md](architecture_comparison.md)

## F3022 RAG 검색 Tool

- 색인 없음: `NO_INDEX` — 지식 색인이 아직 없습니다. scripts/build_index.py로 먼저 색인을 만들어 주세요.
- 외부 API로 확인할 수 없는 질문 → 선택된 Tool: `['search_knowledge']`

```text
이번 18.7 패치에서 재조합기에 내부 대기열 시스템이 생겼어요. [1]

이제 재조합기를 여러 번 써도 방금 바뀐 아이템으로 바로 되돌아가지 않습니다. [1]

예를 들면 곡궁을 B.F. 대검으로 바꿨다면, 다음 재조합 때 다시 곡궁으로 돌아가지 않아요. [1]

의도는 재조합기를 상향하면서, 같은 아이템이 반복돼서 답답한 상황을 줄이는 쪽입니다. [1]

일반적인 팁으로는, 이제 재조합기를 좀 더 믿고 남는 조합 아이템을 돌려볼 만해졌어요.

다만 핵심 딜러 아이템이 이미 맞춰졌으면 무리해서 돌리기보다 탱템이나 남는 부품 정리에 쓰는 게 안전합니다.
```

## F3023 캘린더 연동 Tool

- 로컬 저장소 구현체로 일정 조회: `저녁 약속`
- 조회한 일정을 제약 판단에 반영: 20:00~22:30 중 '저녁 약속 21:00~21:40'을 빼고 20:00~21:00 (60분) → 1판
- 등록 Tool 입력: `{'plan_id': 18}` (계획 식별자만) → #18 계획을 캘린더에 등록했어요: 2026-11-21 20:00~21:00 · TFT 솔로 세션 — 치명적인 꽃 + 가시의 여인
- 같은 계획을 다시 등록하면: #18 계획은 이미 캘린더에 있어요: 2026-11-21 20:00~21:00 · TFT 솔로 세션 — 치명적인 꽃 + 가시의 여인
- Google Calendar 구현체(`GoogleCalendar`)는 같은 메서드(list_events · add_event · find_by_plan)를 구현하며 `CALENDAR_BACKEND=google`로 바꾼다. Tool의 입출력 형식은 그대로다. **OAuth 인증 정보가 없어 실제 Google 계정 연동은 시험하지 못했다.**
