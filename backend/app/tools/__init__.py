"""Tool 레지스트리 (F3001)

Agent 에게는 catalog() 로 이름 · 설명 · 입력 규격만 넘기고, 실행은 run_tool() 로 한다.
Tool 을 추가하려면 함수를 만들고 아래 TOOLS 목록에 Tool(...) 하나를 더한다.
"""
from . import base
from .base import Tool
from .calendar_tools import list_schedule, register_plan
from .knowledge_tools import search_knowledge
from .riot_tools import get_match_detail, get_rank, get_recent_matches
from .youtube_tools import search_guide_videos

TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool(
        name="get_recent_matches",
        description=("사용자나 친구의 최근 TFT 전적을 근거로 계획하거나 질문에 답해야 할 때 가장 먼저 부른다. "
                     "Riot ID로 플레이어 식별자(puuid)와 최근 매치 ID 목록만 준다. "
                     "순위·시너지·플레이 시간이 필요하면 이어서 get_match_detail을 매치마다 부른다."),
        parameters={
            "type": "object",
            "properties": {
                "riot_id": {"type": "string", "description": "'이름#태그' 형식의 Riot ID"},
                "count": {"type": "integer", "minimum": 1, "maximum": 60, "default": 20,
                          "description": "가져올 최근 매치 수. 말하지 않았으면 생략한다"},
            },
            "required": ["riot_id"],
        },
        func=get_recent_matches,
    ),
    Tool(
        name="get_match_detail",
        description=("get_recent_matches가 준 매치 ID마다 부른다. 그 판에서 플레이어의 순위, 탈락 시점(플레이 시간), "
                     "활성화한 시너지와 유닛을 알려 준다. 덱 추천이나 가능 판수 계산에 필요하다. "
                     "더블업에서 친구와 함께한 판인지 보려면 puuids에 두 사람을 넣는다."),
        parameters={
            "type": "object",
            "properties": {
                "match_id": {"type": "string", "description": "get_recent_matches가 준 매치 ID"},
                "puuids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 2,
                           "description": "[나] 또는 [나, 친구]의 puuid"},
            },
            "required": ["match_id", "puuids"],
        },
        func=get_match_detail,
    ),
    Tool(
        name="get_rank",
        description=("사용자가 목표 티어를 말했거나 현재 티어·LP를 물었을 때만 부른다. "
                     "솔로 또는 더블업 랭크의 티어, 단계, LP를 준다."),
        parameters={
            "type": "object",
            "properties": {
                "puuid": {"type": "string", "description": "get_recent_matches가 준 puuid"},
                "mode": {"type": "string", "enum": ["solo", "duo"], "default": "solo"},
            },
            "required": ["puuid"],
        },
        func=get_rank,
    ),
    Tool(
        name="search_guide_videos",
        description=("추천할 덱이 정해진 뒤, 사용자에게 참고할 공략 영상을 함께 보여 줄 때 부른다. "
                     "공략 영상은 덱을 핵심 유닛 이름으로 부르므로 키워드는 [핵심 유닛, 시너지] 순으로 넘긴다. "
                     "검색어는 Tool이 만든다."),
        parameters={
            "type": "object",
            "properties": {
                "keywords": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3,
                             "description": "한글 키워드 (예: ['시비르', '악의 여단']). get_match_detail의 name_ko 값을 쓴다"},
                "set_number": {"type": "integer", "description": "get_match_detail이 준 set_number"},
            },
            "required": ["keywords", "set_number"],
        },
        func=search_guide_videos,
    ),
    # ── 로컬 서버 API 툴 (심화) ──
    Tool(
        name="search_knowledge",
        kind="local",
        description=("패치 변경 사항, 시너지 · 아이템 · 증강 효과, 게임 모드 규칙처럼 외부 API로 확인할 수 없는 "
                     "TFT 정보를 물었을 때 부른다. 공식 패치 노트와 위키백과 색인에서 근거 문서를 찾아 준다."),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "사용자의 질문"},
                "k": {"type": "integer", "minimum": 1, "maximum": 8, "default": 4},
            },
            "required": ["query"],
        },
        func=search_knowledge,
    ),
    Tool(
        name="list_schedule",
        kind="local",
        description="세션을 계획할 날짜에 이미 잡힌 일정을 확인할 때 부른다. 일정과 겹치는 시간은 플레이 시간에서 뺀다.",
        parameters={
            "type": "object",
            "properties": {"play_date": {"type": "string", "description": "YYYY-MM-DD"}},
            "required": ["play_date"],
        },
        func=list_schedule,
    ),
    Tool(
        name="register_plan",
        kind="local",
        description=("사용자가 저장한 계획을 캘린더에 등록해 달라고 할 때 부른다. 계획 식별자만 넘기면 "
                     "제목과 시각은 서버가 저장소에서 읽는다."),
        parameters={
            "type": "object",
            "properties": {"plan_id": {"type": "integer", "description": "저장된 계획의 plan_id"}},
            "required": ["plan_id"],
        },
        func=register_plan,
    ),
]}


def catalog() -> list[dict]:
    """Agent 에게 넘기는 것은 이름 · 설명 · 입력 규격뿐"""
    return [{"name": t.name, "description": t.description, "parameters": t.parameters}
            for t in TOOLS.values()]


def run_tool(name: str, args: dict | None = None) -> dict:
    tool = TOOLS.get(name)
    if tool is None:
        return base.fail(base.BAD_ARGUMENT, f"'{name}'라는 Tool은 없습니다.")
    if not isinstance(args, (dict, type(None))):
        return base.fail(base.BAD_ARGUMENT, "Tool 입력은 객체여야 합니다.")
    return tool.run(**(args or {}))
