"""계획 저장소 (F3015, F3016)

같은 날짜에 시간이 겹치는 계획이 있으면 저장을 막지 않고, 겹치는 계획 목록을 함께 돌려준다.
모드는 가리지 않는다 — 솔로 세션과 더블업 약속도 같은 사람의 시간이다.
"""
import json
from datetime import datetime

from ..db import connect
from ..events import KST

FIELDS = ("mode", "play_date", "start_time", "end_time", "riot_id", "partner_riot_id",
          "decks", "estimated_games", "lp_per_game_needed", "memo")


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _range(start: str, end: str) -> tuple[int, int]:
    s, e = _minutes(start), _minutes(end)
    return (s, e + 1440) if e <= s else (s, e)     # 자정을 넘기면 다음 날로 본다


def _row(r) -> dict:
    d = dict(r)
    d["decks"] = json.loads(d["decks"])
    return d


def find_overlaps(play_date: str, start: str, end: str, exclude_id: int | None = None) -> list[dict]:
    s, e = _range(start, end)
    with connect() as conn:
        rows = conn.execute("SELECT * FROM plans WHERE play_date = ?", (play_date,)).fetchall()
    out = []
    for r in rows:
        if exclude_id is not None and r["plan_id"] == exclude_id:
            continue
        os_, oe = _range(r["start_time"], r["end_time"])
        if s < oe and os_ < e:
            out.append(_row(r))
    return out


def create(data: dict) -> tuple[dict, list[dict]]:
    overlaps = find_overlaps(data["play_date"], data["start_time"], data["end_time"])
    now = datetime.now(KST).isoformat(timespec="seconds")
    values = {k: data.get(k) for k in FIELDS}
    values["decks"] = json.dumps(values.get("decks") or [], ensure_ascii=False)
    with connect() as conn:
        cur = conn.execute(
            f"INSERT INTO plans ({', '.join(FIELDS)}, created_at, updated_at) "
            f"VALUES ({', '.join('?' * len(FIELDS))}, ?, ?)",
            (*values.values(), now, now))
        plan_id = cur.lastrowid
    return get(plan_id), overlaps


def list_all() -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM plans ORDER BY play_date, start_time").fetchall()
    return [_row(r) for r in rows]


def get(plan_id: int) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM plans WHERE plan_id = ?", (plan_id,)).fetchone()
    return _row(r) if r else None


def update(plan_id: int, data: dict) -> tuple[dict | None, list[dict]]:
    if get(plan_id) is None:
        return None, []
    overlaps = find_overlaps(data["play_date"], data["start_time"], data["end_time"], exclude_id=plan_id)
    values = {k: data.get(k) for k in FIELDS}
    values["decks"] = json.dumps(values.get("decks") or [], ensure_ascii=False)
    now = datetime.now(KST).isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute(f"UPDATE plans SET {', '.join(f'{k} = ?' for k in FIELDS)}, updated_at = ? "
                     f"WHERE plan_id = ?", (*values.values(), now, plan_id))
    return get(plan_id), overlaps


def delete(plan_id: int) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM plans WHERE plan_id = ?", (plan_id,))
    return cur.rowcount > 0
