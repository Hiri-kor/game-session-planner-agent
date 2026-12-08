"""이상 징후 판정 저장소 (F3020) — 판정과 LLM 진단을 구분해 저장한다. 진단은 경고 수에 섞지 않는다."""
import json
from datetime import datetime

from ..db import connect
from ..events import KST


def save(session_id: str, run_id: str, checkpoint: str, result: dict, diagnosis_status: str = "none") -> int:
    warnings = {"warnings": result["warnings"], "reason": result.get("reason"), "stats": result.get("stats")}
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO evaluations (session_id, run_id, checkpoint, verdict, warnings, diagnosis_status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (session_id, run_id, checkpoint, result["verdict"], json.dumps(warnings, ensure_ascii=False),
             diagnosis_status, datetime.now(KST).isoformat(timespec="milliseconds")))
    return cur.lastrowid


def set_diagnosis(eval_id: int, text: str | None, status: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE evaluations SET diagnosis = ?, diagnosis_status = ? WHERE id = ?", (text, status, eval_id))


def _row(r) -> dict:
    d = dict(r)
    w = json.loads(d.pop("warnings"))
    d.update(warnings=w["warnings"], reason=w.get("reason"), stats=w.get("stats"))
    return d


def get(run_id: str, checkpoint: str) -> dict | None:
    """메인 Agent가 참조하는 판정 결과. 로깅 Agent가 꺼져 있으면 None."""
    with connect() as conn:
        r = conn.execute("SELECT * FROM evaluations WHERE run_id = ? AND checkpoint = ? ORDER BY id DESC LIMIT 1",
                         (run_id, checkpoint)).fetchone()
    return _row(r) if r else None


def list_session(session_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM evaluations WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
    return [_row(r) for r in rows]


def delete_session(session_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM evaluations WHERE session_id = ?", (session_id,))
