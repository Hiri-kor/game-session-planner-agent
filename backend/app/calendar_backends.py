"""캘린더 구현체 (F3023) — 같은 입출력으로 로컬 저장소와 Google Calendar를 바꿔 끼운다.

CALENDAR_BACKEND=local  (기본) SQLite calendar_events 테이블
CALENDAR_BACKEND=google        Google Calendar API (primary 캘린더)

Google 인증 (한 번만, backend 폴더에서):
    1. Google Cloud Console → Calendar API 사용 설정 → OAuth 클라이언트 ID(데스크톱 앱) 만들기
    2. 받은 JSON을 backend/data/google_credentials.json 으로 저장 (커밋 제외)
    3. python -m app.calendar_backends --auth   → 브라우저 로그인 → backend/data/google_token.json 생성
"""
import sys
from datetime import date, datetime, timedelta

from . import settings
from .db import connect
from .events import KST
from .tools.config import DATA_DIR

SCOPES = ["https://www.googleapis.com/auth/calendar"]
CREDENTIALS = DATA_DIR / "google_credentials.json"
TOKEN = DATA_DIR / "google_token.json"


class CalendarConfigError(Exception):
    """캘린더 인증 · 설정이 안 됨"""


class LocalCalendar:
    name = "local"

    def list_events(self, play_date: str) -> list[dict]:
        with connect() as conn:
            rows = conn.execute("SELECT * FROM calendar_events WHERE play_date = ? ORDER BY start_time",
                                (play_date,)).fetchall()
        return [{k: r[k] for k in ("event_id", "play_date", "start_time", "end_time", "title", "plan_id")}
                for r in rows]

    def add_event(self, play_date: str, start_time: str, end_time: str, title: str,
                  plan_id: int | None = None) -> dict:
        with connect() as conn:
            cur = conn.execute("INSERT INTO calendar_events (play_date, start_time, end_time, title, plan_id, "
                               "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                               (play_date, start_time, end_time, title, plan_id,
                                datetime.now(KST).isoformat(timespec="seconds")))
        return {"event_id": cur.lastrowid, "play_date": play_date, "start_time": start_time,
                "end_time": end_time, "title": title, "plan_id": plan_id}

    def find_by_plan(self, plan_id: int) -> dict | None:
        with connect() as conn:
            r = conn.execute("SELECT * FROM calendar_events WHERE plan_id = ?", (plan_id,)).fetchone()
        return {k: r[k] for k in ("event_id", "play_date", "start_time", "end_time", "title", "plan_id")} if r else None

    def delete_event(self, event_id) -> bool:
        with connect() as conn:
            cur = conn.execute("DELETE FROM calendar_events WHERE event_id = ?", (event_id,))
        return cur.rowcount > 0


class GoogleCalendar:
    name = "google"

    def _service(self):
        if not TOKEN.exists():
            raise CalendarConfigError("Google Calendar 인증이 필요합니다 (python -m app.calendar_backends --auth).")
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
                TOKEN.write_text(creds.to_json(), encoding="utf-8")
            else:
                raise CalendarConfigError("Google Calendar 인증이 만료되었습니다. 다시 인증해 주세요.")
        return build("calendar", "v3", credentials=creds, cache_discovery=False)

    @staticmethod
    def _to_event(item: dict) -> dict | None:
        s, e = item.get("start", {}), item.get("end", {})
        if "dateTime" not in s:          # 종일 일정은 시간대를 막지 않는 것으로 본다
            return None
        st = datetime.fromisoformat(s["dateTime"]).astimezone(KST)
        en = datetime.fromisoformat(e["dateTime"]).astimezone(KST)
        pid = item.get("extendedProperties", {}).get("private", {}).get("plan_id")
        return {"event_id": item["id"], "play_date": st.date().isoformat(), "start_time": st.strftime("%H:%M"),
                "end_time": en.strftime("%H:%M"), "title": item.get("summary", "(제목 없음)"),
                "plan_id": int(pid) if pid else None}

    def list_events(self, play_date: str) -> list[dict]:
        d = date.fromisoformat(play_date)
        start = datetime.combine(d, datetime.min.time(), KST)
        items = self._service().events().list(
            calendarId="primary", timeMin=start.isoformat(), timeMax=(start + timedelta(days=1)).isoformat(),
            singleEvents=True, orderBy="startTime").execute().get("items", [])
        return [ev for ev in (self._to_event(i) for i in items) if ev]

    def add_event(self, play_date: str, start_time: str, end_time: str, title: str,
                  plan_id: int | None = None) -> dict:
        d = date.fromisoformat(play_date)
        st = datetime.combine(d, datetime.strptime(start_time, "%H:%M").time(), KST)
        en = datetime.combine(d, datetime.strptime(end_time, "%H:%M").time(), KST)
        if en <= st:
            en += timedelta(days=1)      # 자정을 넘기는 세션
        body = {"summary": title, "start": {"dateTime": st.isoformat(), "timeZone": "Asia/Seoul"},
                "end": {"dateTime": en.isoformat(), "timeZone": "Asia/Seoul"}}
        if plan_id is not None:
            body["extendedProperties"] = {"private": {"plan_id": str(plan_id)}}
        return self._to_event(self._service().events().insert(calendarId="primary", body=body).execute())

    def find_by_plan(self, plan_id: int) -> dict | None:
        items = self._service().events().list(calendarId="primary", privateExtendedProperty=f"plan_id={plan_id}",
                                              singleEvents=True).execute().get("items", [])
        return self._to_event(items[0]) if items else None

    def delete_event(self, event_id) -> bool:
        self._service().events().delete(calendarId="primary", eventId=str(event_id)).execute()
        return True


def backend():
    return GoogleCalendar() if settings.CALENDAR_BACKEND == "google" else LocalCalendar()


if __name__ == "__main__" and "--auth" in sys.argv:
    from google_auth_oauthlib.flow import InstalledAppFlow
    if not CREDENTIALS.exists():
        sys.exit(f"{CREDENTIALS} 가 없습니다. OAuth 클라이언트 JSON을 먼저 저장해 주세요.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), SCOPES)
    TOKEN.write_text(flow.run_local_server(port=0).to_json(), encoding="utf-8")
    print(f"인증 완료: {TOKEN}")
