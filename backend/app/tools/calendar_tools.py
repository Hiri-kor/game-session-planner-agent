"""로컬 서버 API 툴 — 일정 조회 · 등록 (F3023)

등록 Tool은 계획 식별자만 받는다. 제목과 시각은 서버가 계획 저장소에서 읽는다
— 모델이 날짜나 시각을 지어내 등록하지 못하게 하기 위해서다.
구현체(로컬 / Google)를 바꿔도 이 Tool의 입출력은 같다.
"""
import re

from . import base

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _backend():
    from ..calendar_backends import backend
    return backend()


def list_schedule(play_date: str) -> dict:
    if not isinstance(play_date, str) or not DATE_RE.match(play_date):
        return base.fail(base.BAD_ARGUMENT, "play_date는 YYYY-MM-DD 형식이어야 합니다.")
    from ..calendar_backends import CalendarConfigError
    cal = _backend()
    try:
        events = cal.list_events(play_date)
    except CalendarConfigError as e:
        return base.fail(base.INVALID_KEY, str(e))
    return base.ok({"play_date": play_date, "backend": cal.name, "events": events})


def register_plan(plan_id: int) -> dict:
    if isinstance(plan_id, bool) or not isinstance(plan_id, int) or plan_id <= 0:
        return base.fail(base.BAD_ARGUMENT, "plan_id는 양의 정수여야 합니다.")
    from ..calendar_backends import CalendarConfigError
    from ..stores import plan_store
    plan = plan_store.get(plan_id)
    if plan is None:
        return base.fail(base.NOT_FOUND, f"#{plan_id} 계획이 없습니다.")
    cal = _backend()
    try:
        existing = cal.find_by_plan(plan_id)
        if existing:
            return base.ok({"event": existing, "backend": cal.name, "already_registered": True})
        mode = "더블업" if plan["mode"] == "duo" else "솔로"
        title = f"TFT {mode} 세션" + (f" — {', '.join(plan['decks'])}" if plan["decks"] else "")
        event = cal.add_event(plan["play_date"], plan["start_time"], plan["end_time"], title, plan_id)
    except CalendarConfigError as e:
        return base.fail(base.INVALID_KEY, str(e))
    return base.ok({"event": event, "backend": cal.name, "already_registered": False})
