"""캘린더 라우터 (F3023) — 일정 조회, 로컬 캘린더에 일정 추가 · 삭제 (시험 · 시연용)"""
from fastapi import APIRouter, HTTPException, Query, Response

from ..calendar_backends import CalendarConfigError, backend
from ..schemas import CalendarEventIn, CalendarEventOut

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


@router.get("", response_model=list[CalendarEventOut])
def list_events(date: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$", examples=["2026-11-21"])):
    try:
        return backend().list_events(date)
    except CalendarConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("", response_model=CalendarEventOut, status_code=201)
def add_event(body: CalendarEventIn):
    """다른 일정을 넣어 두면 세션 계획의 가능 시간에서 빠진다."""
    try:
        return backend().add_event(body.play_date.isoformat(), body.start_time, body.end_time, body.title)
    except CalendarConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{event_id}", status_code=204)
def delete_event(event_id: str):
    try:
        cal = backend()
        ok = cal.delete_event(int(event_id) if cal.name == "local" and event_id.isdigit() else event_id)
    except CalendarConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="그런 일정이 없습니다.")
    return Response(status_code=204)
