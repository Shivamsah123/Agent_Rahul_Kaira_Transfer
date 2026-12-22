import json
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = BASE_DIR / "call_history.db"


def _get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the call_records table if it does not exist."""
    with _get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS call_records (
                call_id TEXT PRIMARY KEY,
                uuid TEXT,
                customer_name TEXT,
                mobile_no TEXT,
                address TEXT,
                start_time TEXT,
                end_time TEXT,
                duration_seconds REAL,
                duration_formatted TEXT,
                total_messages INTEGER,
                disconnect_reason TEXT,
                summary TEXT,
                user_intent TEXT,
                sentiment TEXT,
                key_points_json TEXT,
                transcript_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def save_call_record(record: dict) -> None:
    """Insert or update a call record in SQLite."""
    init_db()
    user_meta = record.get("user_metadata", {})
    metrics = record.get("call_metrics", {})
    analytics = record.get("conversation_analytics", {})
    transcript = record.get("transcript", [])

    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO call_records (
                call_id, uuid, customer_name, mobile_no, address,
                start_time, end_time, duration_seconds, duration_formatted,
                total_messages, disconnect_reason, summary, user_intent,
                sentiment, key_points_json, transcript_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(call_id) DO UPDATE SET
                end_time = excluded.end_time,
                duration_seconds = excluded.duration_seconds,
                duration_formatted = excluded.duration_formatted,
                total_messages = excluded.total_messages,
                disconnect_reason = excluded.disconnect_reason,
                summary = excluded.summary,
                user_intent = excluded.user_intent,
                sentiment = excluded.sentiment,
                key_points_json = excluded.key_points_json,
                transcript_json = excluded.transcript_json
            """,
            (
                record.get("call_id", ""),
                user_meta.get("uuid", ""),
                user_meta.get("name", "Customer"),
                user_meta.get("mobile_no", ""),
                user_meta.get("address", ""),
                metrics.get("start_time", ""),
                metrics.get("end_time", ""),
                float(metrics.get("duration_seconds", 0)),
                metrics.get("duration_formatted", "00m 00s"),
                int(metrics.get("total_messages", len(transcript))),
                metrics.get("disconnect_reason", "Normal"),
                analytics.get("summary", ""),
                analytics.get("user_intent", "Banking, Loan & Fraud Support"),
                analytics.get("sentiment", "Neutral / Inquisitive"),
                json.dumps(analytics.get("key_points", []), ensure_ascii=False),
                json.dumps(transcript, ensure_ascii=False),
            ),
        )
        conn.commit()


def _row_to_record(row: sqlite3.Row) -> dict:
    return {
        "call_id": row["call_id"],
        "user_metadata": {
            "uuid": row["uuid"],
            "name": row["customer_name"],
            "mobile_no": row["mobile_no"],
            "address": row["address"],
        },
        "call_metrics": {
            "start_time": row["start_time"],
            "end_time": row["end_time"],
            "duration_seconds": row["duration_seconds"],
            "duration_formatted": row["duration_formatted"],
            "total_messages": row["total_messages"],
            "disconnect_reason": row["disconnect_reason"],
        },
        "conversation_analytics": {
            "summary": row["summary"],
            "user_intent": row["user_intent"],
            "sentiment": row["sentiment"],
            "key_points": json.loads(row["key_points_json"] or "[]"),
        },
        "transcript": json.loads(row["transcript_json"] or "[]"),
    }


def get_all_call_records() -> list[dict]:
    """Return all saved call records ordered oldest-to-newest."""
    init_db()
    with _get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM call_records ORDER BY created_at ASC, rowid ASC"
        ).fetchall()
    return [_row_to_record(r) for r in rows]


def get_call_record(call_id: str) -> dict | None:
    """Return a single call record by call_id."""
    init_db()
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM call_records WHERE call_id = ?", (call_id,)
        ).fetchone()
    return _row_to_record(row) if row else None
