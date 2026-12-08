# Agent 설계 문서

> 요구사항 정의서 2.4 ~ 2.5절. 구현: `backend/app/agent/`, `events.py`, `logging_agent.py`, `evaluation.py`, `stores/`
>
> 메인 Agent는 두 구조를 모두 갖고 있다. 기본은 **Planner · Worker 구조**(8절, 심화 F3021)이고,
> 1~7절의 **단일 실행 구조**(구조 변경 전)는 `AGENT_ARCH=single`로 고를 수 있다. 분석 · 판단 · 응답 단계는 두 구조가 같은 코드를 쓴다.

## 1. 전체 구조

```mermaid
flowchart LR
    UI[프론트엔드] -->|POST /api/chat| SVC[service.run_chat]
    SVC --> G[메인 Agent<br/>LangGraph]
    G -->|run_tool| T[Tools]
    G -.->|Emitter.emit| BUS((EventBus))
    BUS -.-> LOG[로깅 Agent] --> LDB[(events)]
    BUS -.-> TR[화면용 trace 수집기]
    G --> MEM[(대화 맥락)]
    G -->|저장해줘| PDB[(plans)]
```

- **판단은 코드, 언어는 LLM.** LLM은 ① 조건 추출 · 의도 분류, ② 계산된 사실을 문장으로 옮기기에만 쓴다. 요청 1건당 LLM 호출은 1~2회다.
- 평균 순위, 표본 수, 가능 판수, 판당 필요 LP, 재계획 여부는 모두 `stats.py`와 `nodes.judge`가 계산한다.

## 2. 실행 단계와 단계별 입출력

```
START → analyze ─┬─(Tool 필요)──→ plan → execute → judge ─┬─(재계획)──→ execute
                 │                                        ├─(충족)────→ enrich → respond
                 └─(되묻기·저장·대화·오류)──→ respond      └─(상한·불가)─→ respond → END
```

| 단계 | 노드 | 입력 (상태에서 읽는 값) | 출력 (상태에 쓰는 값) | LLM |
|---|---|---|---|---|
| 요청 분석 | `analyze` | `message`, `memory.cond` | `intent`, `intent_reason`, `cond`(합친 조건), `changed`, `missing` | ✔ 구조화 출력 |
| 작업 계획 | `plan` | `intent`, `cond` | `plan_steps`, `count`, `duo_level`, `step_idx=0` | |
| Tool 호출 | `execute` | `cond`, `count`, `data`, `details` | `data`(puuid · 매치 ID · 랭크), `details`(매치별 통합), `failures`, `fatal` | |
| 제약 판단 | `judge` | `details`, `cond`, `step_idx` | `verdict`, `result`, (재계획 시) `step_idx` · `count` · `duo_level` · `replans` | |
| 보조 정보 | `enrich` | `result.recommended[0]` | `result.videos` | |
| 응답 | `respond` | 위 전부 | `reply`, `status`, `draft_plan`, `saved`, `memory` | ✔ 문장 생성 (실패 시 템플릿) |

**의도(intent)별 경로**

| 의도 | 예 | 경로 |
|---|---|---|
| `plan` | "토요일 8시부터 10시 반 랭겜 계획 짜줘" | 전체 |
| `query_rank` | "내 지금 티어 뭐야?" | 분석 → 계획(매치 1판 + 랭크) → 실행 → 판단 → 응답 |
| `query_stats` | "최근 덱 성적 알려줘" | 분석 → 계획(매치 + 상세) → 실행 → 판단 → 응답 |
| `save` | "그걸로 저장해줘" | 분석 → 응답 (실행 흐름이 직접 저장, Tool 아님) |
| `smalltalk` | "안녕, 뭐 할 수 있어?" | 분석 → 응답 (계획 단계 생략) |

**되묻기 조건** (Tool 호출 전): 계획 의도인데 Riot ID · 날짜 · 시작 시각 · 종료 시각 중 하나라도 없거나, 더블업인데 친구 Riot ID가 없을 때. 종료 시각만 있으면 "시작 시각이 있어야 가능 판수를 계산할 수 있다"고 이유를 함께 묻는다.

## 3. 제약 판단 계산식 (F3008)

| 값 | 계산식 | 출처 |
|---|---|---|
| 통계에 쓰는 판 | 현재 세트(조회한 판 중 최대 `set_number`) **이고** 모드가 랭크(1100) · 일반(1090) — 더블업 근거 ①②는 더블업(1160) | 매치 상세 |
| 덱 | 활성 시너지를 (단계 `style` ↓, 유닛 수 ↓)로 정렬한 상위 2개 | 매치 상세 |
| 핵심 유닛 | 아이템이 가장 많은 유닛 (공략 영상 검색 키워드) | 매치 상세 |
| 덱 통과 | 판수 ≥ `MIN_SAMPLES` **그리고** 평균 순위 ≤ 기준 순위 | 계산 |
| 가능 판수 | ⌊ 가능 시간(분) ÷ (평균 `time_eliminated`(분) + `BUFFER_MIN`) ⌋ | 매치 상세 + 가정값 |
| 더블업 가능 시간 | 두 사람 가능 시간의 교집합. 겹치지 않으면 `infeasible` (재계획 안 함) | 사용자 입력 |
| 남은 LP | 목표 값 − 현재 값. 값 = 티어 순번 × 400 + 단계(IV=0 … I=3) × 100 + LP. 마스터 이상은 단계 없음 | 랭크 조회 |
| 판당 필요 LP | ⌈ 남은 LP ÷ 가능 판수 ⌉ — 순위별 LP 획득량은 확인할 수 없어 **필요한 평균값만** 제시 | 계산 |

**판정 기준값** — `backend/app/settings.py` (2026-11-20 확정, 대표 시나리오 검증에 쓴 값)

| 설정 | 값 | 의미 |
|---|---|---|
| `DEFAULT_MAX_AVG_PLACEMENT` | 4.0 | 사용자가 말하지 않았을 때의 기준 순위 |
| `MIN_SAMPLES` | 2 | 덱별 최소 표본 수 |
| `BUFFER_MIN` | 5분 | 판 사이 여유 시간 (대기열 · 로비, API로 확인 불가 → 응답에 가정값임을 밝힘) |

## 4. 재계획 (F3009)

| 구분 | 내용 |
|---|---|
| 수행 조건 | 통과한 덱이 **하나도 없을 때만** |
| 수행하지 않는 조건 | API 키 오류 · 호출 한도 · 입력 오류 · 없는 Riot ID(다시 해도 같음 → 바로 안내), 더블업 시간 불일치, 가능 판수 0, 최근 매치를 모두 분석함(`exhausted`) |
| 솔로 단계 | 분석 범위 20 → 30 → 45 → 60판 |
| 더블업 단계 | (같은 팀 판, 20) → (각자 더블업 판, 20) → (각자 솔로 판, 20) → (각자 솔로 판, 40) |
| 상한 | 3회 (`REPLAN_LIMIT`). 도달하면 멈추고 사유와 함께 기준 완화를 되묻는다. 친구의 현재 세트 판이 없으면 솔로 계획을 권한다 |
| 결과 재사용 | `details`에 이미 있는 매치는 상세 조회를 다시 부르지 않는다(`reuse` 이벤트). 같은 범위의 매치 목록도 다시 부르지 않는다. 매치 상세는 Tool 캐시(SQLite)에도 영구 보관 |

## 5. 대화 맥락 (F3010)

| 보관함 | 보관하지 않음 |
|---|---|
| 조건 — Riot ID, 친구 Riot ID, 모드, 날짜, 시작 · 종료 시각, 친구 가능 시간, 기준 순위, 목표 티어, 선호 시너지, 분석 판수 | Tool 원본 응답 (매치 상세 등 — Tool 캐시가 따로 관리) |
| 직전 추천 요약 (덱 이름, 예상 판수) | puuid 등 내부 식별자 |
| 저장 대기 중인 계획 초안 | |
| 최근 3턴 요약 (메시지, 상태) | |

- **갱신:** LLM은 이번 메시지에 나온 값만 추출하고, 코드가 이전 조건과 합친다(`memory.merge`). 이번 요청에서 "솔로"라고 말하면 친구 관련 조건을 지운다.
- **범위:** 세션 ID 단위, 서버 프로세스 메모리 (서버를 다시 켜면 비워진다).

## 6. 메인 Agent와 로깅 Agent의 관계 (F3012, F3013)

- 메인 Agent는 `Emitter.emit()`만 부른다. 누가 구독하는지 모르고, `logging_agent`를 import하지 않는다.
- `EventBus.publish()`는 구독자마다 `try/except`로 감싸 호출한다. 구독자가 실패해도 발행자와 다른 구독자는 영향을 받지 않는다.
- 로깅 Agent는 서버 시작 시 `main.py`가 연결한다. `LOGGING_AGENT=off`로 끄고 실행해도 메인 Agent는 정상 응답한다(검증 완료).
- 화면에 보여 줄 실행 과정(trace)은 요청마다 붙는 별도 구독자가 모은다. 로깅 Agent가 꺼져 있어도 화면은 동작한다.

### 이벤트

공통 필드: `session_id`, `run_id`(요청 1건), `seq`(요청 내 순번), `ts`, `type`, `stage`, `data`

| type | 발행 시점 | data |
|---|---|---|
| `run_start` / `run_end` | 요청 시작 · 끝 | `message` / `status`, `elapsed_ms` |
| `stage_start` / `stage_end` | 단계 진입 · 종료 | 단계 결과 요약 (예: analyze 종료 시 `intent`, `reason`, `conditions`, `missing`; judge 종료 시 `verdict`, `recommended`, `games_used`) |
| `tool_call` | Tool 호출 직전 | `tool`, `args` (긴 식별자는 줄임) |
| `tool_result` | Tool 응답 직후 | `tool`, `ok`, `code`, `message`, `ms`, `cached` |
| `llm_decision` | 흐름을 바꾸는 LLM 판단 | `decision="intent"`, `value`, `reason`, `ms` |
| `llm_call` | 흐름을 바꾸지 않는 LLM 호출 | `purpose`, `ms`, `fallback` |
| `replan` | 재계획 결정 | `attempt`, `limit`, `reason`, `change` |
| `reuse` | 이미 확보한 결과 재사용 | `tool`, `count` |

## 7. 저장 구조

SQLite `backend/data/app.sqlite3` (커밋 제외)

**plans** — 계획 1건 = 1행

| 컬럼 | 설명 |
|---|---|
| `plan_id` | PK |
| `mode` | `solo` / `duo` |
| `play_date`, `start_time`, `end_time` | 날짜(필수), HH:MM. 종료 ≤ 시작이면 자정을 넘긴 것으로 본다 |
| `riot_id`, `partner_riot_id` | |
| `decks` | 추천 덱 이름 목록 (JSON) |
| `estimated_games`, `lp_per_game_needed`, `memo` | |
| `created_at`, `updated_at` | KST |

**events** — 이벤트 1개 = 1행, 세션 단위로 조회 (`idx_events_session`)

| 컬럼 | 설명 |
|---|---|
| `id` | PK — 발생 순서 |
| `session_id`, `run_id`, `seq`, `ts`, `type`, `stage` | |
| `data` | 이벤트 내용 (JSON, 가공하지 않음) |

Tool 캐시는 `backend/data/cache.sqlite3`의 `match_cache`(영구), `video_cache`(하루)에 따로 둔다.

---

## 8. Planner · Worker 구조 (심화 F3021)

```
START → analyze ─┬─→ plan(Planner) → work(Worker) → verify(로깅 Agent 판정) ─┬─(이상)→ plan_fix(Planner) → work
                 │                                                          └─→ judge(Planner)
                 │      judge ─┬─(재계획)→ plan     ├─(충족)→ enrich(Planner ↔ Worker) → respond
                 └──────────────────────────────────────────────────────────→ respond → END
```

| 역할 | 하는 일 | 구현 |
|---|---|---|
| **Planner** | 요청 분석, 작업 목록 구성(고정 인자 표시), 제약 판단 · 재계획, 검증 이상 시 작업 목록 재구성, Worker의 계획 변경 요청 반영 | `nodes.analyze`, `planner.py`, `pw_nodes.plan` · `plan_fix` · `enrich`, `nodes.judge` |
| **Worker** | 작업 목록을 Tool 호출로 수행, 실패 대응(재시도 · 건너뜀 · 계획 변경 요청) | `worker.py`, `pw_nodes.work` |
| **로깅 Agent** | 이벤트 수집 · 저장, 실행 중 검증(구간 판정), 요청 끝 판정, 이상 실행 진단 | `logging_agent.py`, `evaluation.py` |

### 작업 목록 형식 (Planner → Worker)

```json
{ "id": "recent:me", "tool": "get_recent_matches",
  "args": { "riot_id": "이름#태그", "count": 20 }, "fixed": ["riot_id", "count"] }
{ "id": "videos:치명적인 꽃 + 가시의 여인", "tool": "search_guide_videos",
  "args": { "keywords": ["아지르"], "set_number": 18 }, "fixed": ["set_number"],
  "candidates": { "keywords": ["치명적인 꽃", "가시의 여인"] } }
```

- `fixed`: 사용자 조건(Riot ID, 날짜, 판수 등)으로 채운 인자. Worker는 바꾸지 않는다.
- `candidates`: 고정되지 않은 인자를 바꿀 때 쓸 수 있는 값. Worker의 LLM은 이 안에서만 고른다.
- 수행 결과 (Worker → Planner): `task_result` 이벤트 — `task_id`, `ok`, `code`, 판수 · 재사용 수 등.

### Agent별 LLM 호출 조건

| Agent | LLM을 부르는 경우 | 부르지 않는 경우 (규칙) |
|---|---|---|
| Planner | 자연어 요청에서 의도 · 조건을 뽑을 때 (`analyze`), 계산된 사실을 응답 문장으로 옮길 때 | "저장해줘", "캘린더에 등록해줘" 같은 짧은 요청(규칙 일치 → `rule_decision`), 작업 목록 구성, 재계획, 작업 목록 재구성, 계획 변경 요청 반영 |
| Worker | Tool이 **인자를 고치면 결과가 달라질 수 있는 실패**(`NO_DATA`, `NOT_FOUND`, `BAD_ARGUMENT`)를 돌려줬고, 그 작업에 고정되지 않은 인자가 있을 때 — 재시도 · 건너뜀 · 계획 변경 요청 중 하나 | 정상 경로, 치명적 실패(`INVALID_KEY`, `RATE_LIMIT` → 멈춤), 필수 인자 누락(Tool 전에 되묻기), 고정 인자만 있는 작업(없는 Riot ID → 되묻기, 매치 상세 실패 → 그 판 제외), 재시도 상한 도달(→ 계획 변경 요청) |
| 로깅 Agent | 요청 끝 판정이 **이상**인 실행의 원인 진단 (백그라운드, 3문장 이내) | 이벤트 수집 · 저장, 모든 판정(규칙), 정상 · 판정 불가 실행 |

### Worker의 실패 대응

| 실패 | 처리 | LLM |
|---|---|---|
| 공략 영상 `NO_DATA` (키워드는 고정 아님) | LLM이 `candidates` 안에서 키워드를 바꿔 같은 Tool로 재시도 (상한 `WORKER_RETRY_LIMIT=2`), 또는 건너뜀 / 계획 변경 요청 | ✔ |
| 재시도 상한 도달 | Planner에게 계획 변경 요청 → Planner가 다음 추천 덱으로 새 영상 작업 | |
| 없는 Riot ID (`NOT_FOUND`, 고정 인자) | 멈추고 사용자에게 되묻기 | |
| 매치 상세 일부 실패 | 그 판만 제외하고 진행 | |
| `INVALID_KEY`, `RATE_LIMIT` | 멈추고 안내 | |
| Worker LLM 꺼짐 (`WORKER_LLM=off`) | 고칠 수 있는 실패도 규칙으로 건너뜀 | |

### 로깅 Agent의 검증과 Planner의 재구성

1. Worker가 작업을 마치면 메인 Agent가 `verify_request`(checkpoint `v1`, `v2`…)를 발행한다.
2. 로깅 Agent는 직전 검증 이후 구간을 규칙으로 판정해 판정 저장소(`evaluations`)에 남긴다.
3. 메인 Agent의 `verify` 노드는 로깅 Agent를 직접 부르지 않고 **판정 저장소를 읽는다.** 로깅 Agent가 없으면 판정이 없을 뿐이고 검증 없이 진행한다(`verification: unavailable`).
4. 판정이 이상이면 Planner가 작업 목록을 다시 구성(`plan_fix`, 상한 1회)하고 Worker가 다시 수행한다. 이미 확보한 결과는 재사용하므로 다시 부르지 않는다.

## 9. 이상 징후 판정 (심화 F3020)

| 규칙 | 판정 시점 | 근거 이벤트 |
|---|---|---|
| 반복 호출 — 같은 Tool이 같은 입력으로 2번 이상 | 실행 중 검증 구간, 요청 끝 | `tool_call`의 `tool` + `args` |
| 계획에 없던 호출 — 계획 · 작업 목록에 없는 Tool | 실행 중 검증 구간, 요청 끝 | `tool_call` vs `stage_end(plan).steps` · `task_list.tasks` |
| 과도한 재계획 — 재계획이 상한에 도달 | 요청 끝 | `replan` 개수 |
| 판정 불가 | — | 근거 이벤트가 없거나, Tool 호출은 있는데 계획 이벤트가 없을 때 |

- 판정은 규칙으로만 하고 LLM을 쓰지 않는다. 이상 판정 실행에만 LLM 진단이 붙고(`diagnosis`), 진단은 경고 목록과 다른 칸에 저장해 경고 수에 섞지 않는다. 진단이 실패해도 판정과 실행 로그는 남는다(`diagnosis_status=failed`).
- 시험용 결함 주입: `FAULT_INJECTION=duplicate_call` / `unplanned_call` (검증 4.6에서만 사용).

**evaluations 테이블**: `id`, `session_id`, `run_id`, `checkpoint`(v1… / final), `verdict`(normal · anomaly · undeterminable), `warnings`(JSON), `diagnosis`, `diagnosis_status`(none · pending · done · failed), `created_at`

## 10. 추가 의도 (심화 F3022, F3023)

| 의도 | 예 | 작업 | 응답 |
|---|---|---|---|
| `query_info` | "이번 패치에서 재조합기 바뀐 거 알려줘" | `search_knowledge` | 근거 문서만으로 답하고 [1] 형식 인용 + 출처 목록. 색인이 없으면 "아직 자료를 모으지 못했다" |
| `calendar_register` | "캘린더에 등록해줘" | (저장 안 된 초안이면 실행 흐름이 먼저 저장) → `register_plan(plan_id)` | 등록한 일정. 이미 등록돼 있으면 그 사실 |

- 세션 계획(`plan`)에는 `list_schedule` 작업이 붙는다. 그날 일정과 겹치는 시간은 가능 시간에서 빼고, 남은 구간 중 가장 긴 연속 구간으로 가능 판수를 계산한다. 남는 시간이 없으면 `infeasible`. 저장 초안도 그 구간으로 만든다.

## 11. 구조 변경 전후 비교

[verification/architecture_comparison.md](verification/architecture_comparison.md) — 재계획 횟수는 같고(Planner 규칙), 정상 경로 Worker LLM은 0회, 차이는 Agent 간 메시지와 실행 중 검증이다.

## 12. 추가 이벤트 (심화)

| type | 보내는 쪽 → 받는 쪽 | data |
|---|---|---|
| `task_list` | Planner → Worker | `tasks`(id, tool, args, fixed, candidates), `reason`(최초 계획 · 재계획 · 재구성 · 보조 정보 · 계획 변경 반영) |
| `task_result` | Worker → Planner | `task_id`, `tool`, `ok`, `code`, `fetched` · `reused` · `failed` 등 |
| `worker_decision` | Worker | `action`(retry · skip · request_plan_change · stop · escalate), `reason`, `llm`(true/false), `new_args` |
| `plan_change_request` | Worker → Planner | `task_id`, `reason` |
| `verify_request` | 메인 Agent → 로깅 Agent | `checkpoint` |
| `verification` | 메인 Agent (판정 저장소에서 읽음) | `checkpoint`, `verdict`, `warnings`, `reason` |
| `rule_decision` | Planner | 규칙으로 내린 의도 판단 (LLM 호출 없음) — `value`, `reason` |

## 13. 답변 품질 개선 — 대화 맥락 · 의도 · 모델 분담

사용자 시험에서 "답이 한정적이고 이해를 못 한다"는 지적을 받아 다음을 바꿨다.

| 문제 | 원인 | 개선 |
|---|---|---|
| "왜 그 덱?", "다른 덱은?"에 "정보가 없다" | LLM에 이전 대화 · 직전 결과를 넘기지 않음, 후속 질문 의도 없음 | 대화 맥락에 최근 대화(사용자 메시지 + 답변 앞부분)와 **직전 결과 요약**(추천 · 제외 덱, 판수 계산, LP)을 보관하고, 분석 · 답변 LLM에 함께 넘김. 의도 `followup` 추가 |
| "골드에서 플래 가려면?", "아지르 덱 운영법"이 엉뚱한 자료 인용 | 조언 요청을 정보 검색으로 분류, 일반 지식 사용 금지 | 의도 `advice` 추가 — 최근 30판 분석(`stats.profile`) + 현재 랭크를 근거로 코칭. 질문에 챔피언 · 시너지가 나오면 공략 영상도 붙임 |
| "최근 판 어땠어?"에 숫자 나열 | 고정 문구 | 순위 분포, 4등 안 · 1등 · 7~8등 비율, 모드별 성적, 덱별 성적, 최근 흐름, 하위권 판 플레이 시간 계산 → 진단 · 근거 · 다음에 해 볼 것 |
| "오늘 저녁에 2시간"을 모두 다시 물음 | 길이 표현 미지원 | `duration_minutes` 추출, 시작 시각이 정해지면 끝 시각 계산, 아는 것을 말하고 모자란 것만 물음 |
| "이름#태그야"의 '야'까지 ID로 저장 | 조사 처리 없음 | 분석 규칙 + Tool이 못 찾으면 문장 끝 조사를 뗀 태그로 한 번 더 찾고, 찾은 ID로 조건을 고침 |
| 답변에 `distinct_decks` 같은 내부 이름 | JSON 키를 그대로 넘김 | 코칭 근거를 우리말 항목으로 바꿔(`humanize_profile`) 넘김 |

**모델 분담**: 조건 추출 · 의도 분류 · Worker 판단은 `OPENAI_MODEL`(gpt-5.4), 사용자가 읽는 답변과 이상 진단은 `ANSWER_MODEL`(gpt-5.5).

**지식 규칙**: 계산한 숫자 · 덱 이름은 그대로 인용하고 바꾸지 않는다. 경제 · 레벨 타이밍 · 아이템 · 배치 같은 일반 운영 지식은 말하되 '일반적인 팁'으로 구분한다. 세트 18의 구체 수치 · 1티어 덱처럼 자료에 없는 것은 단정하지 않고 패치 노트 · 공략 영상을 안내한다.

**의도 목록**: `plan`, `query_rank`, `query_stats`, `advice`, `followup`, `query_info`, `save`, `calendar_register`, `smalltalk`
