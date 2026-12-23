"""提交记录与进度存储（与训练数据库分离，重灌种子数据不会丢失作答记录）。"""
import json
import sqlite3
import threading
from datetime import datetime

from .config import STATE_DB

_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(STATE_DB), timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def init_state_db() -> None:
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS submissions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    base_score REAL NOT NULL,
                    review_json TEXT,
                    adjudication_json TEXT,
                    review_score REAL,
                    final_score REAL,
                    finalized INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
        finally:
            conn.close()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _row_to_sub(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "task": row["task"],
        "payload": json.loads(row["payload_json"]),
        "result": json.loads(row["result_json"]),
        "base_score": row["base_score"],
        "review": json.loads(row["review_json"]) if row["review_json"] else None,
        "adjudication": json.loads(row["adjudication_json"]) if row["adjudication_json"] else None,
        "review_score": row["review_score"],
        "final_score": row["final_score"],
        "finalized": bool(row["finalized"]),
        "created_at": row["created_at"],
    }


def save_submission(task: str, payload: dict, result: dict) -> int:
    with _lock:
        conn = _conn()
        try:
            cur = conn.execute(
                """
                INSERT INTO submissions(task, payload_json, result_json, base_score, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    task,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(result, ensure_ascii=False),
                    float(result.get("score", 0.0)),
                    _now(),
                ),
            )
            return int(cur.lastrowid)
        finally:
            conn.close()


def get_submission(submission_id: int) -> dict | None:
    with _lock:
        conn = _conn()
        try:
            row = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
            return _row_to_sub(row)
        finally:
            conn.close()


def save_review(submission_id: int, review: dict) -> None:
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                "UPDATE submissions SET review_json = ? WHERE id = ?",
                (json.dumps(review, ensure_ascii=False), submission_id),
            )
        finally:
            conn.close()


def save_adjudication(submission_id: int, adjudication: dict, review_score: float, final_score: float) -> None:
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                """
                UPDATE submissions
                SET adjudication_json = ?, review_score = ?, final_score = ?, finalized = 1
                WHERE id = ?
                """,
                (
                    json.dumps(adjudication, ensure_ascii=False),
                    review_score,
                    final_score,
                    submission_id,
                ),
            )
        finally:
            conn.close()


def latest_submission(task: str) -> dict | None:
    with _lock:
        conn = _conn()
        try:
            row = conn.execute(
                "SELECT * FROM submissions WHERE task = ? ORDER BY id DESC LIMIT 1", (task,)
            ).fetchone()
            return _row_to_sub(row)
        finally:
            conn.close()


def progress() -> dict:
    tasks = ("diagnosis", "concurrency", "sharding")
    out = {
        t: {"best_score": None, "attempts": 0, "finalized_attempts": 0, "latest_at": None}
        for t in tasks
    }
    with _lock:
        conn = _conn()
        try:
            rows = conn.execute(
                """
                SELECT task,
                       COUNT(*) AS attempts,
                       SUM(CASE WHEN finalized = 1 THEN 1 ELSE 0 END) AS finalized_attempts,
                       MAX(CASE WHEN finalized = 1 THEN final_score END) AS best_score,
                       MAX(created_at) AS latest_at
                FROM submissions
                GROUP BY task
                """
            ).fetchall()
            for row in rows:
                if row["task"] in out:
                    out[row["task"]] = {
                        "best_score": row["best_score"],
                        "attempts": int(row["attempts"] or 0),
                        "finalized_attempts": int(row["finalized_attempts"] or 0),
                        "latest_at": row["latest_at"],
                    }
        finally:
            conn.close()
    return out
