# Tool 정의서

> 구현: `backend/app/tools/`. 설계 과정과 검증으로 바뀐 점은 [기획 문서 2.3절](01_기획_도메인_시나리오_Tool.md#23-tool-설계) 참고.
> 단독 시험: `cd backend && python -m app.tools --riot-id "이름#태그"`

## 1. 공통 약속

```json
{ "ok": true,  "data": { } }
{ "ok": false, "error": { "code": "NO_DATA", "message": "사람이 읽을 안내", "…추가 정보": "" } }
```

- Tool은 예외를 밖으로 던지지 않는다. `Tool.run()`이 인자 오류(`TypeError`)는 `BAD_ARGUMENT`로, 그 밖의 예외는 `UPSTREAM_ERROR`로 바꾼다.
- `message`에 오류 원문(키가 섞인 URL 등)을 넣지 않는다.
- 응답 원본을 넘기지 않고 판단에 쓸 값만 뽑는다. 비어 있는 값은 채우지 않고 `null`로 둔다.
- 필수 Tool 4개는 **외부 API 툴**(`kind="external"`), 심화 Tool 3개는 **로컬 서버 API 툴**(`kind="local"`, 6절)이다.

## 2. 실패 코드와 처리 방식

| 코드 | 뜻 | 발생 예 | Agent의 처리 |
|---|---|---|---|
| `BAD_ARGUMENT` | 입력이 규격과 다름 | Riot ID에 `#` 없음, 범위 밖 판수, 모르는 인자 | 실행 중단, 입력 확인 안내 |
| `INVALID_KEY` | 키 없음 · 만료 · 틀림 | `.env`에 키 없음, Riot 401/403, YouTube `keyInvalid` | 실행 중단(영상 검색은 계속), 설정 안내 (`status=config`) |
| `RATE_LIMIT` | 호출 한도 초과 | Riot 429 (`retry_after` 포함), YouTube `quotaExceeded` | 실행 중단, 잠시 후 시도 안내. 재계획하지 않음 |
| `NOT_FOUND` | 대상 없음 | 없는 Riot ID, 없는 매치 | Riot ID면 되묻기, 매치면 그 판만 제외 |
| `NO_DATA` | 결과가 비었음 | 최근 매치 0판, 관련 영상 0건 | 매치면 빈 목록으로 판단(재계획 · 상한), 영상이면 영상 없이 응답 |
| `NO_RANK` | 해당 랭크 배치 전 | 더블업 랭크 없음 | 판당 필요 LP 생략, 사유 표시 |
| `NOT_TOGETHER` | 매치에 지정한 친구 없음 | `puuids=[나, 친구]`인데 친구가 없는 판 | 그 판을 더블업 통계에서 제외 |
| `UPSTREAM_ERROR` | 외부 API 무응답 · 서버 오류 | 시간 초과, 5xx | 사유 기록 후 다음 단계 진행 |
| `NO_INDEX` | 지식 색인이 아직 없음 | `build_index.py` 실행 전 | "아직 자료를 모으지 못했다"고 답함 |

## 3. Tool 명세

### `get_recent_matches` — 후보 조회 (F3002)

| 항목 | 내용 |
|---|---|
| 설명 (모델이 읽음) | 사용자나 친구의 최근 TFT 전적을 근거로 계획하거나 질문에 답해야 할 때 가장 먼저 부른다. Riot ID로 puuid와 최근 매치 ID 목록만 준다. 순위 · 시너지 · 플레이 시간이 필요하면 이어서 get_match_detail을 매치마다 부른다. |
| 외부 API | ACCOUNT-V1 `by-riot-id` → TFT-MATCH-V1 `matches/by-puuid/{puuid}/ids` (`asia`) |
| 입력 | `riot_id: string` (필수, `이름#태그`), `count: integer` (1~60, 기본 20) |
| 출력 | `{ puuid, riot_id, match_ids[], requested, returned, note }` — 요청보다 적으면 `note`에 실제 범위를 밝힌다 |
| 실패 | `BAD_ARGUMENT`, `INVALID_KEY`, `NOT_FOUND`, `NO_DATA`, `RATE_LIMIT`, `UPSTREAM_ERROR` |

### `get_match_detail` — 상세정보 조회 (F3003)

| 항목 | 내용 |
|---|---|
| 설명 | get_recent_matches가 준 매치 ID마다 부른다. 그 판에서 플레이어의 순위, 탈락 시점(플레이 시간), 활성화한 시너지와 유닛을 알려 준다. 덱 추천이나 가능 판수 계산에 필요하다. 더블업에서 친구와 함께한 판인지 보려면 puuids에 두 사람을 넣는다. |
| 외부 API | TFT-MATCH-V1 `matches/{matchId}` (`asia`) + Data Dragon `ko_KR` (`tft-trait`, `tft-champion`) |
| 입력 | `match_id: string` (필수), `puuids: string[]` (필수, 1~2개) |
| 출력 | `{ match_id, queue_id, game_type, set_number, played_at, cached, players: [{ puuid, placement, time_eliminated_sec, partner_group_id, traits: [{ id, name_ko, style, tier_current, num_units }], units: [{ id, name_ko, star, item_count }] }] }` |
| 판단 불가 처리 | 순위 · 탈락 시점이 없으면 `null` → 그 판을 통계에서 제외. `partner_group_id`가 없으면 `null` → 더블업 근거 ① 건너뜀. 한글 이름이 없으면 `name_ko: null`, 내부 ID 표시 |
| 캐시 | `match_id` 기준 SQLite 영구 캐시 (끝난 매치는 바뀌지 않음) |
| 실패 | `BAD_ARGUMENT`, `INVALID_KEY`, `NOT_FOUND`, `NOT_TOGETHER`, `RATE_LIMIT`, `UPSTREAM_ERROR` |

### `get_rank` — 랭크 조회

| 항목 | 내용 |
|---|---|
| 설명 | 사용자가 목표 티어를 말했거나 현재 티어 · LP를 물었을 때만 부른다. 솔로 또는 더블업 랭크의 티어, 단계, LP를 준다. |
| 외부 API | TFT-LEAGUE-V1 `by-puuid/{puuid}` (`kr`) |
| 입력 | `puuid: string` (필수), `mode: "solo" \| "duo"` (기본 `solo`) |
| 출력 | `{ queue, tier, division, lp, wins, losses }` |
| 실패 | `BAD_ARGUMENT`, `INVALID_KEY`, `NO_RANK`, `RATE_LIMIT`, `UPSTREAM_ERROR` |

### `search_guide_videos` — 보조 정보 검색 (F3004)

| 항목 | 내용 |
|---|---|
| 설명 | 추천할 덱이 정해진 뒤, 사용자에게 참고할 공략 영상을 함께 보여 줄 때 부른다. 공략 영상은 덱을 핵심 유닛 이름으로 부르므로 키워드는 [핵심 유닛, 시너지] 순으로 넘긴다. 검색어는 Tool이 만든다. |
| 외부 API | YouTube Data API v3 `search.list` |
| 입력 | `keywords: string[]` (필수, 1~3개, 각 2글자 이상), `set_number: integer` (필수) |
| 검색어 | Tool이 조합: `롤체 시즌{set_number} {키워드} 덱 공략` — 시즌은 매치 데이터 값 (모델이 추측하지 않음) |
| 거르기 | `regionCode=KR`, `relevanceLanguage=ko`, 최근 60일, 10건 받아 **제목에 키워드가 든 것만** 최대 3건 |
| 출력 | `{ query, videos: [{ title, channel, url, published_at }], cached }` |
| 캐시 | 같은 검색어는 하루 동안 재사용 (하루 할당량 약 100회 검색) |
| 실패 | `BAD_ARGUMENT`, `INVALID_KEY`, `RATE_LIMIT`, `NO_DATA`, `UPSTREAM_ERROR` |

## 4. Tool 사이의 값 전달

```
get_recent_matches ──puuid──────────────────────────────▶ get_rank
        └──match_ids, puuid──▶ get_match_detail ──set_number, 핵심 유닛 · 시너지 name_ko──▶ search_guide_videos
                                      └──placement, time_eliminated, traits──▶ [실행 흐름] 판정
```

## 5. Tool 등록과 확장

1. 함수를 만든다 — 성공은 `base.ok(data)`, 실패는 `base.fail(code, message)`로 돌려준다. HTTP 호출은 `client.get_json()`을 쓰면 상태 코드가 실패 코드로 바뀐다.
2. `tools/__init__.py`의 `TOOLS` 목록에 `Tool(name, description, parameters, func, kind)`를 하나 더한다.
   - `description`에는 기능이 아니라 **언제 부르는지**를 쓴다.
   - `parameters`는 JSON Schema. Agent에게는 `catalog()`로 이름 · 설명 · 스키마만 넘어간다.
   - 로컬 서버 기능을 감싸면 `kind="local"`.
3. 실행은 `run_tool(name, args)` — 없는 Tool이면 `BAD_ARGUMENT`.
4. `python -m app.tools`에 정상 · 실패 호출을 추가해 확인한다.

모델의 판단이 필요 없는 작업(모드 거르기, 덱 정의, 통계 · 시간 · LP 계산, 계획 저장)은 Tool로 두지 않고 실행 흐름이 직접 한다.

---

## 6. 로컬 서버 API 툴 (심화)

`kind="local"` — 이 서비스 서버가 가진 기능을 감싼 Tool.

### `search_knowledge` — RAG 검색 (F3022)

| 항목 | 내용 |
|---|---|
| 설명 | 패치 변경 사항, 시너지 · 아이템 · 증강 효과, 게임 모드 규칙처럼 외부 API로 확인할 수 없는 TFT 정보를 물었을 때 부른다. 공식 패치 노트와 위키백과 색인에서 근거 문서를 찾아 준다. |
| 색인 | 세트 18 공식 패치 노트 18.1 ~ 18.7 + 위키백과 '전략적 팀 전투' → 700자 조각(겹침 100) → GMS `text-embedding-3-small` → Chroma (`backend/data/chroma`). 만들기: `scripts/build_index.py --set 18` |
| 검색 | ① 질문의 핵심 단어(조사 · 질문어 제거)가 든 조각 — 드문 단어일수록 가중치(IDF), 조각의 8% 넘게 나오는 흔한 단어는 제외, 최신 패치 우선 ② 모자라면 의미 유사도로 채움. 패치 노트는 수치 목록이 많아 의미 유사도만으로는 고유 명사 질문을 놓치기 때문 |
| 입력 | `query: string` (필수, 2자 이상), `k: integer` (1~8, 기본 4) |
| 출력 | `{ query, results: [{ title, url, source, snippet, match: "keyword" \| "semantic", keywords \| distance }] }` |
| 실패 | `BAD_ARGUMENT`, `INVALID_KEY`(임베딩 키 없음), **`NO_INDEX`(색인 없음)**, `NO_DATA`, `UPSTREAM_ERROR` |

### `list_schedule` — 일정 조회 (F3023)

| 항목 | 내용 |
|---|---|
| 설명 | 세션을 계획할 날짜에 이미 잡힌 일정을 확인할 때 부른다. 일정과 겹치는 시간은 플레이 시간에서 뺀다. |
| 입력 | `play_date: string` (필수, `YYYY-MM-DD`) |
| 출력 | `{ play_date, backend: "local" \| "google", events: [{ event_id, play_date, start_time, end_time, title, plan_id }] }` |
| 실패 | `BAD_ARGUMENT`, `INVALID_KEY`(Google 인증 없음 · 만료) |

### `register_plan` — 일정 등록 (F3023)

| 항목 | 내용 |
|---|---|
| 설명 | 사용자가 저장한 계획을 캘린더에 등록해 달라고 할 때 부른다. 계획 식별자만 넘기면 제목과 시각은 서버가 저장소에서 읽는다. |
| 입력 | `plan_id: integer` (필수) — **모델이 날짜 · 시각을 지어내 등록하지 못하도록 식별자만 받는다** |
| 출력 | `{ event, backend, already_registered }` — 같은 계획을 다시 등록하면 기존 일정을 돌려준다 |
| 실패 | `BAD_ARGUMENT`, `NOT_FOUND`(없는 계획), `INVALID_KEY` |

### 캘린더 구현체 교체

| 구현체 | 설정 | 저장 위치 |
|---|---|---|
| `LocalCalendar` (기본) | `CALENDAR_BACKEND=local` | SQLite `calendar_events` |
| `GoogleCalendar` | `CALENDAR_BACKEND=google` | Google Calendar `primary` (계획 ID는 `extendedProperties.private.plan_id`) |

두 구현체는 같은 메서드(`list_events`, `add_event`, `find_by_plan`, `delete_event`)를 가지므로 Tool의 입출력은 바뀌지 않는다.
Google 인증: OAuth 클라이언트 JSON을 `backend/data/google_credentials.json`에 두고 `python -m app.calendar_backends --auth` (backend 폴더에서).
