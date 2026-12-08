"""메인 Agent 그래프 (LangGraph) — 두 구조를 모두 만들어 두고 설정(AGENT_ARCH)으로 고른다.

single (구조 변경 전, F3005 ~ F3011):
    START → analyze ─┬─(Tool 필요)──→ plan → execute → judge ─┬─(재계획)──→ execute
                     │                                        ├─(충족)────→ enrich → respond
                     └─(되묻기·저장·대화·오류)──→ respond      └─(상한·불가)─→ respond → END

planner_worker (구조 변경 후, F3021):
    START → analyze ─┬─→ plan(Planner) → work(Worker) → verify(로깅 Agent) ─┬─(이상)→ plan_fix → work
                     │                                                      └─→ judge(Planner)
                     │      judge ─┬─(재계획)→ plan   ├─(충족)→ enrich(Planner ↔ Worker) → respond
                     └──────────────────────────────→ respond → END
"""
from langgraph.graph import END, START, StateGraph

from . import nodes, pw_nodes
from .state import AgentState


def build_single():
    g = StateGraph(AgentState)
    g.add_node("analyze", nodes.analyze)      # 요청 분석 F3005
    g.add_node("plan", nodes.plan)            # 작업 계획 수립 F3006
    g.add_node("execute", nodes.execute)      # Tool 호출 및 결과 통합 F3007
    g.add_node("judge", nodes.judge)          # 제약 적합성 판단 · 재계획 F3008 · F3009
    g.add_node("enrich", nodes.enrich)        # 보조 정보 (공략 영상)
    g.add_node("respond", nodes.respond)      # 최종 응답 F3011

    g.add_edge(START, "analyze")
    g.add_conditional_edges("analyze", nodes.route_after_analyze, {"plan": "plan", "respond": "respond"})
    g.add_edge("plan", "execute")
    g.add_edge("execute", "judge")
    g.add_conditional_edges("judge", nodes.route_after_judge,
                            {"execute": "execute", "enrich": "enrich", "respond": "respond"})
    g.add_edge("enrich", "respond")
    g.add_edge("respond", END)
    return g.compile()


def build_planner_worker():
    g = StateGraph(AgentState)
    g.add_node("analyze", nodes.analyze)        # Planner: 요청 분석 (LLM)
    g.add_node("plan", pw_nodes.plan)           # Planner: 작업 목록
    g.add_node("work", pw_nodes.work)           # Worker: Tool 수행
    g.add_node("verify", pw_nodes.verify)       # 로깅 Agent 판정 읽기
    g.add_node("plan_fix", pw_nodes.plan_fix)   # Planner: 이상 시 작업 목록 재구성
    g.add_node("judge", nodes.judge)            # Planner: 제약 판단 · 재계획
    g.add_node("enrich", pw_nodes.enrich)       # Planner ↔ Worker: 보조 정보
    g.add_node("respond", nodes.respond)        # 최종 응답

    g.add_edge(START, "analyze")
    g.add_conditional_edges("analyze", nodes.route_after_analyze, {"plan": "plan", "respond": "respond"})
    g.add_edge("plan", "work")
    g.add_edge("work", "verify")
    g.add_conditional_edges("verify", pw_nodes.route_after_verify, {"plan_fix": "plan_fix", "judge": "judge"})
    g.add_edge("plan_fix", "work")
    g.add_conditional_edges("judge", pw_nodes.route_after_judge,
                            {"plan": "plan", "enrich": "enrich", "respond": "respond"})
    g.add_edge("enrich", "respond")
    g.add_edge("respond", END)
    return g.compile()


graphs = {"single": build_single(), "planner_worker": build_planner_worker()}
graph = graphs["single"]          # 이전 코드와의 호환용
