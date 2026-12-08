"""대화 요청 라우터"""
from fastapi import APIRouter

from ..agent.service import run_chat
from ..schemas import ChatIn, ChatOut

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("", response_model=ChatOut)
def chat(body: ChatIn):
    """메시지를 메인 Agent에 넘기고, 답변 · 판단 근거 · 실행 과정을 돌려준다."""
    return run_chat(body.message, body.session_id, arch=body.arch, worker_llm=body.worker_llm)
