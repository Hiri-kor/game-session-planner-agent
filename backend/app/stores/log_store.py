"""실행 로그 저장소 (F3013, F3014)

세션 단위로 이벤트를 발생 순서대로 덧붙인다. 목록 · 상세 · 삭제만 제공하고 수정은 두지 않는다
— 기록을 고칠 수 있으면 관찰의 의미가 사라지기 때문이다.
"""
import json

from ..db import connect
from ..events import Event


def append(event: Event) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO events (session_id, run_id, seq, ts, type, stage, data) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (event.session_id, event.run_id, event.seq, event.ts, event.type, event.stage,
             json.dumps(event.data, ensure_ascii=False, default=str)))


def list_sessions() -> list[dict]:
    with connect() as conn:
        rows = conn.execute("""
            SELECT session_id,
                   MIN(ts) AS started_at,
                   MAX(ts) AS last_at,
                   COUNT(*) AS event_count,
                   COUNT(DISTINCT run_id) AS run_count,
                   SUM(CASE WHEN type = 'replan' THEN 1 ELSE 0 END) AS replan_count,
                   SUM(CASE WHEN type = 'tool_call' THEN 1 ELSE 0 END) AS tool_call_count
            FROM events GROUP BY session_id ORDER BY MAX(id) DESC""").fetchall()
        firsts = {r["session_id"]: json.loads(r["data"]).get("message") for r in conn.execute(
            "SELECT session_id, data FROM events WHERE type = 'run_start' "
            "AND id IN (SELECT MIN(id) FROM events WHERE type = 'run_start' GROUP BY session_id)")}
    return [{**dict(r), "first_message": firsts.get(r["session_id"])} for r in rows]


def get_session(session_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM events WHERE session_id = ? ORDER BY id",
                            (session_id,)).fetchall()
    return [{**{k: r[k] for k in ("id", "session_id", "run_id", "seq", "ts", "type", "stage")},
             "data": json.loads(r["data"])} for r in rows]


def get_run(run_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM events WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
    return [{**{k: r[k] for k in ("id", "session_id", "run_id", "seq", "ts", "type", "stage")},
             "data": json.loads(r["data"])} for r in rows]


def delete_session(session_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM events WHERE session_id = ?", (session_id,))
    return cur.rowcount > 0
