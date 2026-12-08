# 검증 스크린샷

명세 4장의 "캡처 첨부" 항목. `scripts/take_screenshots.py`로 찍고 이 폴더에서 관리한다.
화면에 보이는 Riot ID는 `플레이어#****`로 가렸다.

```bash
# 백엔드(8000) · 화면 서버(5500)를 켠 뒤, 프로젝트 루트에서
.venv/Scripts/python scripts/take_screenshots.py --riot-id "이름#태그"          # LLM 없이 찍는 화면
.venv/Scripts/python scripts/take_screenshots.py --riot-id "이름#태그" --llm    # 대화 결과 화면까지
```

| 파일 | 보여 주는 것 | 검증 항목 | 상태 |
|---|---|---|---|
| [01_tool_catalog.png](01_tool_catalog.png) | 등록한 Tool 7개(외부 4 · 로컬 3)와 정상 · 실패 호출 20가지 | 4.1 | ✅ |
| [02_langgraph_graph.png](02_langgraph_graph.png) | LangGraph 그래프 — 구조 변경 전(single) · 후(planner_worker) | 4.2, 4.6 F3021 | ✅ |
| [03_fastapi_docs.png](03_fastapi_docs.png) | 대화 · 계획 · 로그 · 캘린더 · 이미지 API가 서로 다른 경로 | 4.5 | ✅ |
| [04_intro.png](04_intro.png) | 시작 화면 (상점 장식, 예시 요청) | 4.5 | ✅ |
| [05_plans.png](05_plans.png) | 세션 계획 목록 — 날짜 · 시각, 모드, 덱, 예상 판수, 판당 필요 LP | 4.4 | ✅ |
| [06_plan_edit.png](06_plan_edit.png) | 계획 수정 화면 | 4.4 | ✅ |
| [07_logs_evaluation.png](07_logs_evaluation.png) | 실행 기록 — 단계 · Tool 이력 순서, 재계획 3회(꽃잎색), 재사용, 로깅 Agent 이상 판정과 LLM 진단 | 4.3, 4.6 F3020 | ✅ |
| [08_error_llm_token.png](08_error_llm_token.png) | LLM(GMS) 키 · 토큰 문제 안내 배너 | 4.5 (API 키 문제 안내) | ✅ |
| [09_chat_plan_result.png](09_chat_plan_result.png) | 세션 계획 결과 — 덱 카드, 판수 계산, 목표 티어, 공략 영상, 제외 사유 | 4.2, 4.5 | ✅ |
| [10_chat_trace_replan.png](10_chat_trace_replan.png) | 답변 아래 실행 단계 · Tool 이력, 재계획 지점 (재계획 2회, 꽃잎색) | 4.5 | ✅ |
| 11_chat_coaching.png | 전적 분석 · 코칭 답변 | — | ⏳ GMS 토큰 필요 |
| 12_chat_knowledge.png | RAG 답변 — 근거 문서 인용과 출처 | 4.6 F3022 | ⏳ GMS 토큰 필요 |
| [13_chat_processing.png](13_chat_processing.png) | 처리 중 상태 표시 (경과 초, 보내기 비활성) | 4.5 | ✅ |
| 14_mobile.png | 휴대폰 폭(375px) 화면 | — | ⏳ GMS 토큰 필요 |

09 · 10 · 13은 2026-11-20에 `--llm`으로 찍었다. 13은 매치 캐시 때문에 응답이 빨리 와서, 촬영할 때만 `/api/chat` 응답을 화면에 넘기는 시점을 늦춰 처리 중 상태를 잡았다 (요청은 실제로 보냄).
⏳ 항목(11 · 12 · 14)은 명세 필수 확인 항목이 아니라 찍지 않았다.
