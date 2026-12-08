# TFT 세션 플래너

SSAFY 16기 AI 코어 프로젝트로 개인 진행한 결과물을 SSAFY GitLab에서 옮겨 왔습니다. (2026.11)

> 내 TFT(전략적 팀 전투) 전적을 근거로 **솔로·더블업 랭크 세션**을 계획하고, 목표 티어까지의 **판당 필요 LP**를 제시하는 Agent 기반 플래너

AI 코어 프로젝트 3회차 — Agent 기반 도메인 플래너 서비스

```
사용자: 토요일 8시부터 10시 반까지 평균 4등 안쪽 덱으로 계획 짜줘. 목표는 플래티넘

플래너: 최근 솔로 판(랭크 + 일반) 15판을 바탕으로 봤고, 배불뚝이(종료) 15판은 분석에서 뺐습니다.
        · 추천 덱은 치명적인 꽃 + 가시의 여인입니다. 2판, 평균 순위 3.0위, 4등 안 비율 50%
        · 가능 판수는 150분 ÷ (31.7분 + 5분) = 약 4판입니다. 5분은 판 사이 여유 시간 가정값입니다.
        · 골드 IV 62 LP → 플래티넘 IV까지 338 LP, 판당 평균 85 LP가 필요합니다.
        · 제외한 덱은 모두 표본 부족입니다 (각 1판 < 2판).
        · 기준을 넘는 덱이 없어서 분석 범위를 20판 → 30판으로 한 번 다시 잡았습니다.
        · 참고 영상: 【롤토체스 강의】"아지르 디테일 알려드림" 아지르 리롤덱 핵심공략 (링크)
        이 계획을 저장할까요?
```

<sub>실제 실행 결과에서 줄인 것 (2026-11-18, 시나리오 04). 전체 기록은 [docs/verification/scenarios.md](docs/verification/scenarios.md).</sub>

---

## 목차

1. [진행 현황](#진행-현황)
2. [주요 기능](#주요-기능)
3. [시스템 구조](#시스템-구조)
4. [폴더 구조](#폴더-구조)
5. [시작하기](#시작하기)
6. [API 명세 요약](#api-명세-요약)
7. [사용한 외부 API](#사용한-외부-api)
8. [산출물 문서](#산출물-문서)
9. [심화 기능 적용 요약](#심화-기능-적용-요약)

---

## 진행 현황

| 단계                                                 | 상태                                                                                                                  |
| ---------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| 기획 — 도메인 확정, 시나리오, Tool 설계 (2.1 ~ 2.3) | ✅                                                                                                                    |
| 기획 검증 — 외부 API 호출 확인                      | ✅ Riot · Data Dragon · YouTube · GMS 모두 동작 ([결과](docs/01_기획_도메인_시나리오_Tool.md#1일차-기획-검증-결과)) |
| 기획 — Agent 실행 흐름, 저장 구조 (2.4 ~ 2.5)       | ✅ [Agent 설계 문서](docs/03_Agent_설계.md)                                                                            |
| Tool 구현 (F3001 ~ F3004)                            | ✅ 4개 Tool, 정상 · 실패 호출 20가지 시험                                                                            |
| 메인 Agent (F3005 ~ F3011)                           | ✅ LangGraph, 대표 시나리오 8개 검증                                                                                  |
| 로깅 Agent (F3012 ~ F3014)                           | ✅ 로깅 Agent 없이도 메인 Agent 동작 확인                                                                             |
| 계획 관리 · 서버 · 화면 (F3015 ~ F3019)            | ✅                                                                                                                    |
| 검증 결과 문서 · 실행 로그 샘플                     | ✅ [검증 결과](docs/06_검증_결과.md)                                                                                   |
| 심화 기능 (F3020 ~ F3023)                            | ✅ 4개 모두 — [심화 검증](docs/verification/advanced.md), [구조 비교](docs/verification/architecture_comparison.md)    |
| UI 개편                                              | ✅ TFT 테마 (Data Dragon 이미지)                                                                                      |
| 캡처                                                 | ✅ 필수 확인 항목 11장 완료 (선택 화면 11 · 12 · 14 제외) — [screenshots](docs/screenshots/README.md)               |
---

## 주요 기능

### 필수 기능

| 번호  | 기능                   | 설명                                                                  |
| ----- | ---------------------- | --------------------------------------------------------------------- |
| F3001 | Tool 명세 정의 및 등록 | 4개 외부 API Tool의 이름·설명·입력 스키마를 레지스트리에 등록       |
| F3002 | 후보 조회 Tool         | Riot ID로 최근 매치 목록 조회 (`get_recent_matches`)                |
| F3003 | 상세정보 조회 Tool     | 매치별 순위·탈락 시점·시너지, 한글 이름 변환 (`get_match_detail`) |
| F3004 | 보조 정보 검색 Tool    | 추천 덱의 YouTube 공략 영상 검색 (`search_guide_videos`)            |
| F3005 | 사용자 요청 분석       | 날짜·시간·모드·Riot ID·기준 순위·목표 티어 추출                  |
| F3006 | 작업 계획 수립         | 요청에 필요한 Tool과 호출 순서 구성                                   |
| F3007 | Tool 호출 및 결과 통합 | 앞선 Tool 결과를 다음 Tool 입력으로 전달                              |
| F3008 | 제약 적합성 판단       | 덱별 평균 순위, 가능 판수, 판당 필요 LP를 **코드로 계산**       |
| F3009 | 재계획                 | 기준을 넘는 덱이 없으면 분석 범위 확대 (상한 3회)                     |
| F3010 | 대화 맥락 유지         | Riot ID·날짜·기준을 기억하고 바뀐 조건만 갱신                       |
| F3011 | 최종 응답 생성         | 추천 덱, 판단 근거, 제외 사유, 참고 영상 제시                         |
| F3012 | 실행 이벤트 발행       | 단계 진입·종료, Tool 호출, LLM 판단과 이유 발행                      |
| F3013 | 실행 로그 저장         | 로깅 Agent가 구독해 세션 단위로 저장 (LLM 미사용)                     |
| F3014 | 실행 로그 조회 및 삭제 | 목록·상세·삭제 (수정 불가)                                          |
| F3015 | 계획 저장 및 조회      | 같은 날 시간이 겹치면 저장하되 알림                                   |
| F3016 | 계획 수정 및 삭제      | 결과를 화면 목록에 즉시 반영                                          |
| F3017 | 백엔드 API 서버        | FastAPI — 대화, 계획, 로그 API                                       |
| F3018 | 프론트엔드 화면        | 대화 화면, 계획 관리 화면                                             |
| F3019 | 실행 과정 및 상태 표시 | 실행 단계, Tool 호출 이력, 재계획 지점, 오류 안내                     |

### 계획 모드

| 모드             | 설명                                                                                                                                                    |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 솔로             | 내 랭크 + 일반 전적으로 덱 추천, 가능 판수 계산 (종료된 모드는 제외)                                                                                    |
| 더블업           | 두 사람의 가능 시간 교집합 계산, 덱 조합 추천. 함께한 기록이 없으면 근거를 **같은 팀 판 → 각자 더블업 판 → 각자 솔로 판** 순으로 낮춰 계속 동작 |
| 목표 티어 (선택) | 두 모드 모두에서 현재 LP → 목표까지 판당 필요 LP 역산                                                                                                  |

### 심화 기능

[심화 기능 적용 요약](#심화-기능-적용-요약) 참고.

---

## 시스템 구조

```mermaid
flowchart LR
    UI[프론트엔드<br/>대화 · 계획 관리] -->|HTTP| API[FastAPI]
    API --> AG[메인 Agent<br/>LangGraph]
    AG -->|호출| T[Tools]
    T --> R[Riot API]
    T --> D[Data Dragon]
    T --> Y[YouTube API]
    AG -.->|이벤트 발행| BUS((이벤트 버스))
    BUS -.->|구독| LOG[로깅 Agent]
    LOG --> LDB[(실행 로그)]
    API --> PDB[(계획)]
```

메인 Agent 실행 흐름: **요청 분석 → 계획 수립 → Tool 호출 → 판단(필요 시 재계획) → 최종 응답**

- 판단(평균 순위, 가능 판수, 필요 LP)은 LLM이 아니라 코드가 계산한다. LLM은 조건 추출과 응답 작성만 맡는다.
- 로깅 Agent가 없거나 실패해도 메인 Agent는 정상 동작한다. 발행자는 구독자를 알지 못한다.

---

## 폴더 구조

```
.
├── backend/
│   ├── app/
│   │   ├── main.py            # 앱 생성, CORS, 라우터 등록, 로깅 Agent 연결
│   │   ├── schemas.py         # 요청·응답 Pydantic 모델
│   │   ├── settings.py        # 판정 기준값(확정), 재계획 상한, 게임 모드
│   │   ├── db.py              # SQLite (계획 · 실행 로그)
│   │   ├── events.py          # 실행 이벤트 발행 · 구독 (EventBus, Emitter)
│   │   ├── logging_agent.py   # 로깅 서브 Agent — 이벤트 저장(LLM 미사용) · 검증 · 이상 실행 진단
│   │   ├── evaluation.py      # 이상 징후 판정 규칙 (F3020)
│   │   ├── rag.py             # 지식 색인 · 하이브리드 검색 (F3022)
│   │   ├── calendar_backends.py  # 캘린더 구현체 — 로컬 / Google (F3023)
│   │   ├── agent/             # 메인 Agent
│   │   │   ├── graph.py       # LangGraph 그래프 — single / planner_worker
│   │   │   ├── nodes.py       # 분석 · 계획 · 실행 · 판단 · 응답 노드, 재계획
│   │   │   ├── planner.py     # Planner — 작업 목록 (F3021)
│   │   │   ├── worker.py      # Worker — 작업 수행, 실패 대응 LLM 판단 (F3021)
│   │   │   ├── pw_nodes.py    # Planner · Worker 구조 노드 (검증, 재구성)
│   │   │   ├── stats.py       # 제약 판단 계산 (덱 통계, 가능 판수, LP 역산)
│   │   │   ├── llm.py         # 조건 추출 · 응답 문장 생성 (GMS)
│   │   │   ├── memory.py      # 대화 맥락
│   │   │   ├── state.py       # 단계 사이에 전달하는 상태
│   │   │   └── service.py     # 대화 요청 1건 처리
│   │   ├── stores/            # 계획 · 실행 로그 · 이상 징후 판정 저장소
│   │   ├── api/               # chat.py, plans.py, logs.py, calendar.py
│   │   └── tools/             # 외부 API Tool
│   │       ├── __init__.py    # Tool 레지스트리 (TOOLS, catalog, run_tool)
│   │       ├── __main__.py    # Tool 단독 시험 (python -m app.tools)
│   │       ├── base.py        # 공통 응답 형식 ok/fail, 실패 코드, Tool 클래스
│   │       ├── riot_tools.py  # get_recent_matches, get_match_detail, get_rank
│   │       ├── youtube_tools.py  # search_guide_videos
│   │       ├── client.py      # HTTP 상태 → 실패 코드 변환
│   │       ├── cache.py       # SQLite 캐시 (매치 영구, 영상 하루)
│   │       ├── ddragon.py     # 내부 ID → 한글 이름
│   │       └── config.py      # 환경변수, 주소
│   ├── data/                  # SQLite DB (커밋 제외)
│   └── requirements.txt
├── frontend/                  # index.html, style.css, app.js — 대화 · 계획 관리 · 실행 로그
├── scripts/
│   ├── check_apis.py          # 기획 검증 — 외부 API·LLM 호출 확인
│   ├── build_index.py         # RAG 색인 만들기 (패치 노트 · 위키백과)
│   ├── run_scenarios.py       # 대표 시나리오 실행 → docs/verification/
│   ├── verify_advanced.py     # 심화 기능 검증 → docs/verification/advanced.md
│   ├── compare_arch.py        # 구조 변경 전후 비교 → docs/verification/architecture_comparison.md
│   └── take_screenshots.py    # 검증 스크린샷 촬영 → docs/screenshots/
├── docs/                      # 산출물 문서├── .env.example
└── README.md
```

---

## 시작하기

### 1. 요구 사항

- Python 3.10 이상
- Riot 계정, Google 계정

### 2. 설치

명세서가 정한 라이브러리 버전을 쓰도록 프로젝트 전용 가상환경을 만든다 (`.venv`, 커밋 제외).

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r backend/requirements.txt      # macOS/Linux: .venv/bin/python
```

아래 명령의 `python`은 가상환경의 Python이다. 가상환경을 활성화하거나(`.venv\Scripts\activate`) 경로를 직접 쓴다.

### 3. API 키 발급

| 키                  | 발급처                | 만료 · 한도                                     |
| ------------------- | --------------------- | ------------------------------------------------ |
| `RIOT_API_KEY`    | Riot Developer Portal | **24시간마다 만료** · 1초 20회, 2분 100회 |
| `YOUTUBE_API_KEY` | Google Cloud Console  | 만료 없음 · 하루 10,000 units (검색 약 100회)   |
| `OPENAI_API_KEY`  | SSAFY GMS 또는 OpenAI | 발급처 정책을 따름                               |

Data Dragon은 키가 필요 없다. 화면 문구는 사이트 개편에 따라 조금 다를 수 있다.

<details>
<summary><b>Riot API 키</b> — Development Key</summary>

1. [developer.riotgames.com](https://developer.riotgames.com/) 접속 → 오른쪽 위 **LOGIN** → Riot 계정으로 로그인 (처음이면 개발자 약관 동의)
2. **Dashboard**의 **DEVELOPMENT API KEY** 영역에서 로봇 확인 체크 → **REGENERATE API KEY**
3. 나타난 `RGAPI-…` 값을 복사해 `.env`의 `RIOT_API_KEY`에 넣는다

- **24시간마다 만료된다.** 작업을 시작할 때마다 2번을 다시 하고 `.env`를 갱신한다. 만료되거나 인식되지 않는 키로 호출하면 `401 Unknown apikey` 또는 `403`이 온다.
- 만료 기한이 없는 Personal / Production Key는 앱 등록 후 심사를 거쳐야 하므로 이 프로젝트에서는 쓰지 않는다.

</details>

<details>
<summary><b>YouTube Data API 키</b></summary>

1. [console.cloud.google.com](https://console.cloud.google.com/) 접속 → Google 계정으로 로그인 (결제 정보 등록 불필요)
2. 프로젝트 선택 메뉴 → **새 프로젝트** → 이름 입력 → 만들기 → 만든 프로젝트를 선택
3. **API 및 서비스 → 라이브러리** → `YouTube Data API v3` 검색 → **사용**
4. **API 및 서비스 → 사용자 인증 정보 → + 사용자 인증 정보 만들기 → API 키**
5. (권장) 키 **수정 → API 제한사항 → 키 제한** → `YouTube Data API v3`만 선택 → 저장
6. `AIza…` 값을 복사해 `.env`의 `YOUTUBE_API_KEY`에 넣는다

- 할당량은 태평양 시간 자정(한국 시간 오후 4~5시)에 초기화된다.

</details>

<details>
<summary><b>LLM 키</b> — SSAFY GMS 또는 OpenAI</summary>

1. [gms.ssafy.io](https://gms.ssafy.io/web/)에서 GMS 키를 발급받는다
2. `.env`의 `OPENAI_API_KEY`에 넣는다

- GMS 키를 쓸 때는 엔드포인트가 **반드시 GMS를 거친다**: `OPENAI_BASE_URL=https://gms.ssafy.io/gmsapi/api.openai.com/v1`
- **GMS 키가 없으면 OpenAI 키로 실행할 수 있다.** [platform.openai.com](https://platform.openai.com/api-keys)에서 발급한 키를 `OPENAI_API_KEY`에 넣고 `OPENAI_BASE_URL` 줄을 지우면(비워 두면) `https://api.openai.com/v1`로 호출한다. 계정에서 쓸 수 없는 모델이면 `OPENAI_MODEL`, `ANSWER_MODEL`을 바꾼다.
- `langchain-openai`와 `openai` 라이브러리가 `OPENAI_API_KEY`, `OPENAI_BASE_URL`을 자동으로 읽으므로 코드에 주소나 키를 적지 않는다.

</details>

### 4. 환경변수 설정

```bash
cp .env.example .env     # 프로젝트 루트에서 실행한 뒤 키를 채운다
```

| 변수                 | 필수 | 예 / 기본값                                       | 설명                                       |
| -------------------- | ---- | ------------------------------------------------- | ------------------------------------------ |
| `RIOT_API_KEY`     | ✔   | `RGAPI-…`                                      | Riot Development Key                       |
| `YOUTUBE_API_KEY`  | ✔   | `AIza…`                                        | YouTube Data API v3 키                     |
| `OPENAI_API_KEY`   | ✔   |                                                   | GMS 키 또는 OpenAI 키                      |
| `OPENAI_BASE_URL`  |      | `https://gms.ssafy.io/gmsapi/api.openai.com/v1` | LLM 엔드포인트. GMS 키일 때 필수, 비우면 OpenAI |
| `OPENAI_MODEL`     |      | `gpt-5.4`                                       | 조건 추출 · 의도 분류 · Worker 판단 모델 |
| `ANSWER_MODEL`     |      | `gpt-5.5`                                       | 사용자가 읽는 답변 · 이상 진단 작성 모델  |
| `AGENT_ARCH`       |      | `planner_worker`                                | 메인 Agent 구조 (`single`: 구조 변경 전) |
| `WORKER_LLM`       |      | `on`                                            | Worker의 실패 대응 LLM 판단                |
| `LOGGING_AGENT`    |      | `on`                                            | `off`면 로깅 Agent 없이 실행             |
| `CALENDAR_BACKEND` |      | `local`                                         | `google`이면 Google Calendar             |
| `EMBED_MODEL`      |      | `text-embedding-3-small`                        | RAG 임베딩 모델 (GMS)                      |

- `=` 뒤에 따옴표나 공백 없이 값을 붙여 쓴다.
- `.env`는 `.gitignore`에 포함되어 커밋되지 않는다. 키를 소스코드에 직접 적지 않는다.

### 5. 외부 API 호출 확인

```bash
python scripts/check_apis.py --riot-id "이름#태그"
python scripts/check_apis.py --riot-id "이름#태그" --partner "친구#태그"   # 더블업 확인 포함
```

모든 항목이 `PASS`이면 키와 네트워크 설정이 끝난 것이다.

Tool 하나하나의 정상·실패 응답은 이렇게 확인한다.

```bash
cd backend
python -m app.tools --riot-id "이름#태그"
```

### 6. RAG 색인 만들기 (심화 F3022)

```bash
python scripts/build_index.py --set 18       # 세트 18 공식 패치 노트 7개 + 위키백과 → backend/data/chroma
```

색인이 없으면 정보 질문에 "아직 자료를 모으지 못했다"(`NO_INDEX`)고 답한다.

### 7. 실행

```bash
# 터미널 1 — 백엔드
cd backend
uvicorn app.main:app --reload          # http://localhost:8000/docs

# 터미널 2 — 프론트엔드
cd frontend
python -m http.server 5500             # http://localhost:5500
```

화면은 **작전 회의(대화) / 세션 계획 / 실행 기록** 세 탭이다. 추천 결과는 핵심 유닛 스플래시 아트를 깐 덱 카드, 가능 판수, 랭크 엠블럼(현재 → 목표), 공략 영상 썸네일로 보여 준다. "Agent가 거친 단계 보기"를 펼치면 실행 단계와 Tool 호출 이력이 순서대로 나오고, 재계획 지점은 꽃잎색으로 표시된다.

로깅 Agent를 끄고 실행하려면(메인 Agent가 구독자 없이도 동작하는지 확인):

```bash
LOGGING_AGENT=off uvicorn app.main:app          # PowerShell: $env:LOGGING_AGENT="off"; uvicorn app.main:app
```

### 8. 검증 재현

```bash
python scripts/run_scenarios.py --riot-id "이름#태그"
```

시나리오 8개(Tool 불필요, 되묻기, 한 번에 충족, 재계획, 상한 도달, Tool 실패, 대화 맥락, 더블업 대체)를 실행하고 결과와 실행 로그를 `docs/verification/`에 저장한다. Riot ID는 게임 이름과 태그 모두 기본으로 가린다.

```bash
python scripts/verify_advanced.py --riot-id "이름#태그"     # 심화 기능 4개
python scripts/compare_arch.py --riot-id "이름#태그"        # 구조 변경 전후 비교
```

### 9. Google Calendar 연동 (선택)

1. Google Cloud Console → **Google Calendar API** 사용 설정 → OAuth 클라이언트 ID(데스크톱 앱) 만들기
2. 받은 JSON을 `backend/data/google_credentials.json`으로 저장 (커밋 제외)
3. `cd backend && python -m app.calendar_backends --auth` → 브라우저 로그인 → `google_token.json` 생성
4. `.env`에 `CALENDAR_BACKEND=google`

---

## API 명세 요약

전체 명세는 [API 명세서](docs/04_API_명세서.md) 참고.

| 메서드                | 경로                                   | 설명                                                      |
| --------------------- | -------------------------------------- | --------------------------------------------------------- |
| POST                  | `/api/chat`                          | 대화 요청 — 답변, 판단 근거, 저장 초안, 실행 과정(trace) |
| POST                  | `/api/plans`                         | 계획 저장 — 같은 날 겹치는 계획을 `overlaps`로 알림    |
| GET                   | `/api/plans`                         | 계획 목록                                                 |
| GET                   | `/api/plans/{plan_id}`               | 계획 상세                                                 |
| PUT                   | `/api/plans/{plan_id}`               | 계획 수정                                                 |
| DELETE                | `/api/plans/{plan_id}`               | 계획 삭제                                                 |
| GET                   | `/api/logs`                          | 실행 로그 목록 (세션 단위)                                |
| GET                   | `/api/logs/{session_id}`             | 실행 로그 상세 (발생 순서)                                |
| DELETE                | `/api/logs/{session_id}`             | 실행 로그 삭제                                            |
| GET                   | `/api/logs/{session_id}/evaluations` | 로깅 Agent의 이상 징후 판정 · 진단                       |
| GET · POST · DELETE | `/api/calendar`                      | 일정 조회 · 추가 · 삭제                                 |
| GET                   | `/api/assets`                        | 화면 장식용 게임 이미지 주소 (Data Dragon)                |
| GET                   | `/api/health`                        | 서버 · 로깅 Agent · 구조 설정                           |

실행 로그는 기록의 신뢰성을 위해 수정 API를 두지 않는다.

---

## 사용한 외부 API

| API                                                      | 제공 정보                                                                                               | 출처                                                                        | 호출 한도                                         | 이용 조건                                                                         |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------- | ------------------------------------------------- | --------------------------------------------------------------------------------- |
| Riot Games API (ACCOUNT-V1, TFT-MATCH-V1, TFT-LEAGUE-V1) | Riot ID → puuid, 매치 목록·상세, 랭크                                                                 | [developer.riotgames.com](https://developer.riotgames.com/)                  | 1초 20회, 2분 100회 (Development Key)             | Riot Developer 정책. 본 서비스는 경기 전 계획만 다루며 경기 중 실시간 기능은 없다 |
| Riot Data Dragon                                         | TFT 시너지·유닛 한글 이름, 화면의 게임 이미지(챔피언 스플래시 · 시너지 아이콘 · 랭크 엠블럼 · 전장) | [Data Dragon](https://developer.riotgames.com/docs/lol#data-dragon)          | 명시 한도 없음 (정적 파일)                        | Riot 정책                                                                         |
| YouTube Data API v3                                      | 공략 영상 제목·채널·링크                                                                              | [developers.google.com/youtube/v3](https://developers.google.com/youtube/v3) | 하루 10,000 units (`search.list` 1회 100 units) | YouTube API Services 약관                                                         |

### 호출하는 엔드포인트

| Tool                    | API                 | 메서드 · 경로                                                                                                            | 라우팅                                    |
| ----------------------- | ------------------- | ------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------- |
| `get_recent_matches`  | ACCOUNT-V1          | `GET /riot/account/v1/accounts/by-riot-id/{gameName}/{tagLine}`                                                         | `asia.api.riotgames.com`                |
|                         | TFT-MATCH-V1        | `GET /tft/match/v1/matches/by-puuid/{puuid}/ids?count=`                                                                 | `asia.api.riotgames.com`                |
| `get_match_detail`    | TFT-MATCH-V1        | `GET /tft/match/v1/matches/{matchId}`                                                                                   | `asia.api.riotgames.com`                |
|                         | Data Dragon         | `GET /api/versions.jsonGET /cdn/{version}/data/ko_KR/tft-trait.json``GET /cdn/{version}/data/ko_KR/tft-champion.json` | `ddragon.leagueoflegends.com`           |
| `get_rank`            | TFT-LEAGUE-V1       | `GET /tft/league/v1/by-puuid/{puuid}`                                                                                   | `kr.api.riotgames.com`                  |
| `search_guide_videos` | YouTube Data API v3 | `GET /youtube/v3/search`                                                                                                | `www.googleapis.com`                    |
| (메인 Agent)            | GMS (OpenAI 호환)   | `POST /chat/completions`                                                                                                | `gms.ssafy.io/gmsapi/api.openai.com/v1` |

- **Riot 라우팅 주의:** 계정·매치는 **지역 주소**(`asia`), 랭크·소환사는 **서버 주소**(`kr`)를 쓴다. 섞어 쓰면 `404`가 온다.
- Riot 키는 URL이 아니라 `X-Riot-Token` 헤더로 보낸다. YouTube 키는 `key` 쿼리 파라미터로 보낸다.
- 매치 목록 API에는 게임 모드 필터가 없으므로, 상세 조회 후 `queue_id`로 거른다 (랭크 `1100`, 일반 `1090`, 더블업 `1160`).
- Riot 키는 발급 직후 1~2분 동안 `401 Unknown apikey`가 올 수 있다. 잠시 기다린 뒤 다시 시도한다.

### 호출 한도 대응

| API     | 한도                                              | 대응                                                                                                                             |
| ------- | ------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| Riot    | 1초 20회, 2분 100회                               | 끝난 매치의 상세 정보는 바뀌지 않으므로 **SQLite에 영구 캐시**한다. 재계획할 때도 캐시를 재사용한다. 분석 범위는 최대 60판 |
| YouTube | 하루 10,000 units (`search.list` 1회 100 units) | 같은 검색어의 결과를 **하루 동안 캐시**한다. 영상은 추천 덱이 정해진 뒤에만 검색한다                                       |

한도를 넘기면(`429`) Tool은 `RATE_LIMIT` 실패 코드와 `Retry-After` 대기 시간을 돌려준다. 다시 시도해도 같은 결과이므로 재계획하지 않고 사용자에게 안내한다.

### 오류 처리

모든 Tool은 예외를 밖으로 던지지 않고 같은 형식으로 답한다.

```json
{ "ok": true,  "data": { } }
{ "ok": false, "error": { "code": "INVALID_KEY", "message": "사용자에게 보여 줄 안내" } }
```

| HTTP 상태                     | 실패 코드          | 화면 안내                                   |
| ----------------------------- | ------------------ | ------------------------------------------- |
| `401`, `403` 또는 키 없음 | `INVALID_KEY`    | API 키 설정 안내 (Riot 키는 만료 여부 확인) |
| `404`                       | `NOT_FOUND`      | Riot ID나 대상을 다시 확인하도록 안내       |
| `429`                       | `RATE_LIMIT`     | 잠시 후 다시 시도하도록 안내                |
| `5xx`, 시간 초과            | `UPSTREAM_ERROR` | 일시적 오류 안내, 나머지 단계는 계속 진행   |
| `200`이지만 결과 없음       | `NO_DATA`        | 결과가 없다고 안내                          |

전체 실패 코드는 [기획 문서 2.3절](docs/01_기획_도메인_시나리오_Tool.md#실패-코드) 참고.

### 키 보안

- 키는 `.env`에만 두고 소스코드와 커밋에 남기지 않는다.
- 화면과 로그에는 키와 오류 원문을 노출하지 않는다. 오류 원문에는 키가 들어간 URL이 섞일 수 있으므로 실패 코드와 안내 문구만 보여 준다.
- `scripts/check_apis.py`가 저장하는 실제 응답(`scripts/samples/`)에는 Riot ID가 들어 있으므로 커밋하지 않는다.

---

## 게임 이미지와 Riot 고지

비상업 학습 프로젝트로, 화면의 게임 이미지는 Riot의 개발자용 정적 데이터인 **Data Dragon**에서 불러온다(`/api/assets`). 화면 하단에 Riot 팬 프로젝트 고지문을 표시한다.

> TFT 세션 플래너 isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.

---

## 산출물 문서

| 문서                                                                  | 경로                                                                                                                   | 상태                               |
| --------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| 요구사항 정의서 — 기획 (도메인, 시나리오, Tool 설계, 기획 검증 결과) | [docs/01_기획_도메인_시나리오_Tool.md](docs/01_기획_도메인_시나리오_Tool.md)                                            | ✅                                 |
| 요구사항 정의서 — 요구사항 표                                        | [docs/02_요구사항_정의서.md](docs/02_요구사항_정의서.md)                                                                | ✅                                 |
| Agent 설계 문서                                                       | [docs/03_Agent_설계.md](docs/03_Agent_설계.md)                                                                          | ✅                                 |
| API 명세서                                                            | [docs/04_API_명세서.md](docs/04_API_명세서.md)                                                                          | ✅                                 |
| Tool 정의서                                                           | [docs/05_Tool_정의서.md](docs/05_Tool_정의서.md)                                                                        | ✅                                 |
| 검증 결과                                                             | [docs/06_검증_결과.md](docs/06_검증_결과.md)                                                                            | ✅                                 |
| 대표 시나리오 기록 · 실행 로그 샘플                                  | [docs/verification/scenarios.md](docs/verification/scenarios.md), [samples/](docs/verification/samples/)                 | ✅                                 |
| 심화 기능 검증 · 구조 전후 비교                                      | [advanced.md](docs/verification/advanced.md), [architecture_comparison.md](docs/verification/architecture_comparison.md) | ✅                                 |
| 검증 스크린샷                                                         | [docs/screenshots/](docs/screenshots/README.md)                                                                         | ✅ 11 / 14장 (필수 확인 항목 모두) |
---

## 심화 기능 적용 요약

| 번호  | 기능                      | 적용 내용                                                                                                                                                                                                                                          |
| ----- | ------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| F3020 | 로깅 Agent 이상 징후 판단 | 반복 호출 · 계획 외 호출 · 과도한 재계획을 **규칙으로** 판정 (실행 중 검증 + 요청 끝). 근거가 없으면 '판정 불가'. 이상 실행에만 LLM이 3문장 이내로 원인 진단, 판정과 분리 저장                                                             |
| F3021 | Planner · Worker 구조    | Planner가 고정 인자를 표시한 작업 목록을 만들고 Worker가 수행. 로깅 Agent 판정이 이상이면 Planner가 작업 목록 재구성. Worker는 인자를 고칠 수 있는 실패에서만 LLM 판단(재시도 · 건너뜀 · 계획 변경 요청), 정상 경로 LLM 0회. 구조 전후 비교 포함 |
| F3022 | RAG 검색 Tool             | 세트 18 공식 패치 노트 + 위키백과를 GMS 임베딩으로 Chroma에 색인, 키워드(IDF) + 의미 하이브리드 검색, 근거 · 출처 제시, 색인 없으면 `NO_INDEX`                                                                                                  |
| F3023 | 캘린더 연동 Tool          | 일정 조회 · 등록 Tool, 로컬 구현체로 동작 확인 · Google Calendar 구현체로 교체 가능. 그날 일정은 가능 시간에서 빼고, 등록 Tool은 계획 ID만 받음. Google 실연동은 OAuth 인증 정보가 있어야 시험 가능                                              |

Agent별 LLM 호출 조건은 [Agent 설계 문서 8절](docs/03_Agent_설계.md#8-planner--worker-구조-심화-f3021) 참고.

---

## 회고

### API 사용

- Riot · YouTube · GMS · Data Dragon 네 가지 외부 API를 Tool로 감싸 Agent가 호출하게 만들면서, 같은 데이터라도 API마다 인증 방식 · 호출 한도 · 오류 형식이 모두 달라 Tool 단위로 실패 코드를 통일하는 작업이 중요하다는 것을 배웠다.
- 특히 Riot Development Key는 24시간마다 만료되고 2분 100회 한도가 있어, 기획 단계에서 `check_apis.py`로 호출을 먼저 확인하고 반복 호출을 줄이도록 설계한 것이 이후 개발을 안정적으로 만들었다.
- LLM이 혼자 추측하던 답변을 실제 매치 기록 · 랭크 · 공략 영상 같은 API 응답에 근거해 만들게 하자 챗봇의 답변이 훨씬 구체적이고 믿을 만해졌고, 결국 챗봇의 퀄리티는 모델보다 어떤 데이터를 얼마나 정확히 가져오느냐에 달려 있다는 것을 느꼈다. 또한 LLM 세션이 만료되면 앞서 나눈 조건과 맥락이 끊겨 답변 품질이 크게 떨어지므로, 조건 · 직전 추천을 서버에 따로 보관해 세션이 바뀌어도 대화를 이어 갈 수 있게 하는 것이 챗봇 퀄리티에 중요하다는 것을 알게 되었다.
