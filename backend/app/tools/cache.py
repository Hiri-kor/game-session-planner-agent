"""SQLite 캐시 — Riot 호출 한도(2분 100회)와 YouTube 할당량(하루 100회 검색) 대응

· 매치 상세: 끝난 매치는 바뀌지 않으므로 영구 보관한다. 재계획 때 재사용된다 (F3009).
· 영상 검색: 같은 검색어는 같은 날 하루 동안 재사용한다.
"""
import json
import sqlite3
from datetime import date

from .config import DATA_DIR

DB_PATH = DATA_DIR / "cache.sqlite3"


def _conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS match_cache "
                 "(match_id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS video_cache "
                 "(query TEXT PRIMARY KEY, body TEXT NOT NULL, day TEXT NOT NULL)")
    return conn


def get_match(match_id: str) -> dict | None:
    with _conn() as conn:
        row = conn.execute("SELECT body FROM match_cache WHERE match_id = ?",
                           (match_id,)).fetchone()
    return json.loads(row[0]) if row else None


def put_match(match_id: str, body: dict) -> None:
    with _conn() as conn:
        conn.execute("INSERT OR REPLACE INTO match_cache VALUES (?, ?)",
                     (match_id, json.dumps(body, ensure_ascii=False)))


def get_videos(query: str) -> list | None:
    with _conn() as conn:
        row = conn.execute("SELECT body FROM video_cache WHERE query = ? AND day = ?",
                           (query, date.today().isoformat())).fetchone()
    return json.loads(row[0]) if row else None


def put_videos(query: str, videos: list) -> None:
    with _conn() as conn:
        conn.execute("INSERT OR REPLACE INTO video_cache VALUES (?, ?, ?)",
                     (query, json.dumps(videos, ensure_ascii=False), date.today().isoformat()))
