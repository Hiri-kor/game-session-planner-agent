# API 명세서

- 기본 주소: `http://localhost:8000`
- 자동 문서: `http://localhost:8000/docs` (요청 · 응답 모델은 `backend/app/schemas.py`)
- 공통 오류 형식: `{"detail": "사람이 읽을 안내"}` — 입력 오류(422)는 `"fields": ["start_time", …]`를 함께 준다. 서버 오류 상세는 노출하지 않는다.

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/api/chat` | 대화 요청 |
| POST | `/api/plans` | 계획 저장 |
| GET | `/api/plans` | 계획 목록 |
| GET | `/api/plans/{plan_id}` | 계획 상세 |
| PUT | `/api/plans/{plan_id}` | 계획 수정 |
| DELETE | `/api/plans/{plan_id}` | 계획 삭제 |
| GET | `/api/logs` | 실행 로그 목록 (세션 단위) |
| GET | `/api/logs/{session_id}` | 실행 로그 상세 (발생 순서) |
| DELETE | `/api/logs/{session_id}` | 실행 로그 삭제 |
| GET | `/api/health` | 서버 · 로깅 Agent 상태 |

실행 로그에는 수정 API(PUT/PATCH)가 없다 — 호출하면 `405`.

---

## POST `/api/chat`

메시지를 메인 Agent에 넘기고 답변, 판단 근거, 실행 과정을 돌려준다.

**요청**

```json
{ "message": "토요일 8시부터 10시 반까지 랭겜 계획 짜줘", "session_id": "fefc40909ee9" }
```

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `message` | string (1~1000자) | ✔ | 사용자 메시지 |
| `session_id` | string | | 이어지는 대화면 이전 응답의 값. 없으면 새 세션 |

**응답 200**

```json
{
  "session_id": "fefc40909ee9",
  "run_id": "3b1c9a20",
  "reply": "최근 솔로 판(랭크 + 일반) 15판을 바탕으로 …\n이 계획을 저장할까요?",
  "status": "ok",
  "intent": "plan",
  "result": {
    "mode": "solo",
    "basis": "최근 솔로 판 (랭크 + 일반)",
    "games_used": 15,
    "excluded_modes": { "배불뚝이(종료)": 15 },
    "threshold": { "max_avg_placement": 4.0, "min_samples": 2 },
    "recommended": [ { "deck": "치명적인 꽃 + 가시의 여인", "games": 2, "avg_placement": 3.0,
                       "top4_rate_pct": 50, "traits": ["치명적인 꽃", "가시의 여인"], "carry": "아지르" } ],
    "excluded_decks": [ { "deck": "나무정령 + 싸움꾼", "games": 1, "avg_placement": 2.0,
                          "reason": "표본 부족 (1판 < 2판)" } ],
    "time": { "start": "20:00", "end": "22:30", "window_min": 150, "avg_play_min": 31.7,
              "buffer_min": 5, "per_game_min": 36.7, "estimated_games": 4 },
    "lp": { "current": "골드 IV 62 LP", "target": "플래티넘 IV", "remaining_lp": 338, "lp_per_game_needed": 85 },
    "replans": [ { "attempt": 1, "reason": "기준을 넘는 덱이 없음", "change": "분석 범위 20판 → 30판" } ],
    "videos": [ { "title": "…", "channel": "…", "url": "https://www.youtube.com/watch?v=…", "published_at": "2026-11-16" } ]
  },
  "draft_plan": { "mode": "solo", "play_date": "2026-11-21", "start_time": "20:00", "end_time": "22:30",
                  "riot_id": "이름#태그", "partner_riot_id": null, "decks": ["치명적인 꽃 + 가시의 여인"],
                  "estimated_games": 4, "lp_per_game_needed": 85 },
  "saved": null,
  "trace": [ { "seq": 1, "ts": "2026-11-18T13:02:11.120+09:00", "type": "run_start", "stage": null,
               "data": { "message": "…" } } ],
  "elapsed_ms": 5917
}
```

| `status` | 뜻 | 화면 처리 |
|---|---|---|
| `ok` | 정상 응답 | `draft_plan`이 있으면 저장 버튼 |
| `ask` | 조건이 부족해 되물음 (또는 Riot ID를 찾지 못함) | |
| `saved` | "저장해줘"로 계획 저장 — `saved.plan`, `saved.overlaps` | 겹침이 있으면 안내 |
| `limit` | 재계획 상한 도달 또는 더 분석할 매치 없음 | 기준 완화 제안 |
| `infeasible` | 시간 조건상 불가 (더블업 시간 불일치, 한 판보다 짧음) | |
| `config` | API 키 없음 · 만료 | 설정 안내 배너 |
| `error` | 그 밖의 오류 (호출 한도 등) | |

`trace`의 이벤트 종류는 [Agent 설계 문서 6절](03_Agent_설계.md#이벤트) 참고.

---

## 계획

### 계획 형식 (요청 `PlanIn`)

| 필드 | 타입 | 필수 | 규칙 |
|---|---|---|---|
| `mode` | `"solo"` \| `"duo"` | | 기본 `solo` |
| `play_date` | date (`YYYY-MM-DD`) | ✔ | |
| `start_time`, `end_time` | string | ✔ | `HH:MM` (24시간제). 종료 ≤ 시작이면 자정을 넘긴 것으로 본다 |
| `riot_id` | string | ✔ | `이름#태그` |
| `partner_riot_id` | string | | `이름#태그` |
| `decks` | string[] | | |
| `estimated_games` | int ≥ 0 | | |
| `lp_per_game_needed` | int | | |
| `memo` | string (≤ 200자) | | |

응답 `PlanOut`은 위 필드 + `plan_id`, `created_at`, `updated_at`.

### POST `/api/plans` → 201

```json
{
  "plan": { "plan_id": 2, "play_date": "2026-11-21", "start_time": "21:00", "end_time": "21:30", "…": "…" },
  "overlaps": [ { "plan_id": 1, "start_time": "20:00", "end_time": "22:30", "…": "…" } ]
}
```

같은 날짜에 시간이 겹치는 계획이 있어도 **저장하고**, 그 계획들을 `overlaps`로 돌려준다.

### GET `/api/plans` → 200

`PlanOut[]` (날짜 · 시작 시각 순)

### GET `/api/plans/{plan_id}` → 200 / 404

### PUT `/api/plans/{plan_id}` → 200 / 404

요청은 `PlanIn` 전체. 응답은 POST와 같은 `{plan, overlaps}` (자기 자신은 겹침에서 제외).

### DELETE `/api/plans/{plan_id}` → 204 / 404

---

## 실행 로그

### GET `/api/logs` → 200

```json
[ { "session_id": "a5444f182239", "started_at": "2026-11-18T13:20:01.002+09:00", "last_at": "…",
    "event_count": 55, "run_count": 1, "replan_count": 0, "tool_call_count": 21,
    "first_message": "최근 덱 성적 알려줘" } ]
```

### GET `/api/logs/{session_id}` → 200 / 404

```json
[ { "id": 101, "session_id": "a5444f182239", "run_id": "9c0d…", "seq": 1, "ts": "…",
    "type": "run_start", "stage": null, "data": { "message": "…" } } ]
```

발생 순서(`id`)대로. 다른 세션의 이벤트는 섞이지 않는다.

### DELETE `/api/logs/{session_id}` → 204 / 404

---

## GET `/api/health` → 200

```json
{ "status": "ok", "logging_agent": true, "subscribers": 1 }
```

---

## 심화 기능 API

### POST `/api/chat` 추가 필드

| 필드 | 타입 | 설명 |
|---|---|---|
| `arch` (요청) | `"planner_worker"` \| `"single"` | 구조 비교용. 비우면 서버 설정 `AGENT_ARCH` (기본 `planner_worker`) |
| `worker_llm` (요청) | bool | Worker의 LLM 판단 켜기. 비우면 서버 설정 `WORKER_LLM` |
| `arch` (응답) | string | 실제로 실행한 구조 |

`intent`에 `query_info`(TFT 정보 질문 → `result.sources`), `calendar_register`(캘린더 등록)가 추가됐다.

### GET `/api/logs/{session_id}/evaluations` → 200

로깅 Agent의 이상 징후 판정 (F3020). 요청마다 실행 중 검증(`v1`, `v2`…)과 요청 끝(`final`) 판정이 남는다.

```json
[ { "id": 31, "session_id": "…", "run_id": "…", "checkpoint": "final", "verdict": "anomaly",
    "warnings": [ { "type": "excessive_replan", "count": 3, "message": "재계획이 상한(3회)에 도달함" } ],
    "reason": null, "stats": { "events": 140, "tool_calls": 65, "replans": 3 },
    "diagnosis": "문제는 Planner와 Judge 쪽입니다. …", "diagnosis_status": "done",
    "created_at": "2026-11-18T13:11:20.512+09:00" } ]
```

| 필드 | 설명 |
|---|---|
| `verdict` | `normal` / `anomaly` / `undeterminable`(판정 불가) |
| `warnings` | 규칙 판정 근거 — `repeated_call`, `unplanned_call`, `excessive_replan` |
| `diagnosis` | LLM 원인 진단 (이상 실행에만, 판정과 분리) |
| `diagnosis_status` | `none`(호출 안 함) / `pending` / `done` / `failed` |

`DELETE /api/logs/{session_id}`는 판정도 함께 지운다.

### 캘린더 (F3023)

현재 구현체(`CALENDAR_BACKEND`: `local` / `google`)를 그대로 쓴다.

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/calendar?date=YYYY-MM-DD` | 그날 일정 |
| POST | `/api/calendar` | 일정 추가 — 세션 계획의 가능 시간에서 빠진다 (시험 · 시연용) |
| DELETE | `/api/calendar/{event_id}` | 일정 삭제 |

요청 `{ "play_date": "2026-11-21", "start_time": "21:00", "end_time": "21:40", "title": "저녁 약속" }`
응답 `{ "event_id": 1, "play_date": "2026-11-21", "start_time": "21:00", "end_time": "21:40", "title": "저녁 약속", "plan_id": null }`
— 계획을 등록한 일정은 `plan_id`가 채워진다. Google 인증이 안 되어 있으면 400.

### GET `/api/health` 추가 필드

`arch`, `worker_llm`, `calendar` — 현재 서버 설정.

### GET `/api/assets` → 200 / 503

화면 장식용 게임 이미지 주소 (Riot Data Dragon). 현재 세트 기준.

```json
{ "version": "16.23.1", "set": 18,
  "champions": { "아지르": "https://ddragon.leagueoflegends.com/cdn/16.23.1/img/tft-champion/TFT18_Azir_splash_centered_5.TFT_Set18.png" },
  "costs": { "아지르": 3 },
  "traits": { "치명적인 꽃": "…/img/tft-trait/Trait_Icon_18_FloraFatalis.TFT_Set18.png" },
  "regalia": { "GOLD": "…/img/tft-regalia/TFT_Regalia_Gold.png" },
  "queues": { "1100": "…/img/tft-queue/….png" },
  "arenas": [ "…/img/tft-arena/1029.png" ] }
```
