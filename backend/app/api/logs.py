"""실행 로그 라우터 (F3014) — 목록 · 상세 · 삭제만. 수정 API는 두지 않는다."""
from fastapi import APIRouter, HTTPException, Response

from ..schemas import Evaluation, LogEvent, LogSession
from ..stores import eval_store, log_store

router = APIRouter(prefix="/api/logs", tags=["logs"])


@router.get("", response_model=list[LogSession])
def list_logs():
    """세션 단위 실행 로그 목록 (최근 순)"""
    return log_store.list_sessions()


@router.get("/{session_id}", response_model=list[LogEvent])
def get_log(session_id: str):
    """한 세션의 이벤트를 발생 순서대로"""
    rows = log_store.get_session(session_id)
    if not rows:
        raise HTTPException(status_code=404, detail="그런 세션의 실행 로그가 없습니다.")
    return rows


@router.get("/{session_id}/evaluations", response_model=list[Evaluation])
def get_evaluations(session_id: str):
    """로깅 Agent의 이상 징후 판정과 LLM 진단 (F3020)"""
    return eval_store.list_session(session_id)


@router.delete("/{session_id}", status_code=204)
def delete_log(session_id: str):
    if not log_store.delete_session(session_id):
        raise HTTPException(status_code=404, detail="그런 세션의 실행 로그가 없습니다.")
    eval_store.delete_session(session_id)
    return Response(status_code=204)
