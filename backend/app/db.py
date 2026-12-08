"""SQLite — 계획 저장소와 실행 로그 저장소가 함께 쓰는 DB (backend/data/app.sqlite3, 커밋 제외)"""
import sqlite3

from .tools.config import DATA_DIR

DB_PATH = DATA_DIR / "app.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
    plan_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    mode                TEXT NOT NULL,
    play_date           TEXT NOT NULL,
    start_time          TEXT NOT NULL,
    end_time            TEXT NOT NULL,
    riot_id             TEXT NOT NULL,
    partner_riot_id     TEXT,
    decks               TEXT NOT NULL,          -- JSON 목록
    estimated_games     INTEGER,
    lp_per_game_needed  INTEGER,
    memo                TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL,
    run_id      TEXT NOT NULL,
    seq         INTEGER NOT NULL,
    ts          TEXT NOT NULL,
    type        TEXT NOT NULL,
    stage       TEXT,
    data        TEXT NOT NULL                   -- JSON
);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, id);
CREATE TABLE IF NOT EXISTS evaluations (                -- 로깅 Agent의 이상 징후 판정 (F3020)
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id        TEXT NOT NULL,
    run_id            TEXT NOT NULL,
    checkpoint        TEXT NOT NULL,                    -- 'v1', 'v2'… (실행 중 검증) / 'final' (요청 끝)
    verdict           TEXT NOT NULL,                    -- normal / anomaly / undeterminable
    warnings          TEXT NOT NULL,                    -- JSON 목록 (판정 근거)
    diagnosis         TEXT,                             -- LLM 원인 진단 (판정과 분리)
    diagnosis_status  TEXT NOT NULL,                    -- none / pending / done / failed
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_eval_run ON evaluations(run_id, checkpoint);
CREATE TABLE IF NOT EXISTS calendar_events (            -- 로컬 캘린더 (F3023)
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    play_date   TEXT NOT NULL,
    start_time  TEXT NOT NULL,
    end_time    TEXT NOT NULL,
    title       TEXT NOT NULL,
    plan_id     INTEGER,
    created_at  TEXT NOT NULL
);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn
