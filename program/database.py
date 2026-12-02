from __future__ import annotations

from datetime import datetime, timedelta

import csv
import json
import sqlite3
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

from inspection_evidence import report_evidence
from inspection_events import event_snapshots, store_inspection_events
from inspection_intervals import interval_history
from score_rules import COMP_BONUS, WATCH_THRESHOLD, public_rules

from config import (
    DATA_FILE,
    DB_FILE,
    HISTORY_START,
    INSPECTION_CHANNELS,
    REPLAY_DELAY_SECONDS,
    REPLAY_END,
    REPLAY_START,
    SCHEMA_FILE,
)


SENSOR_COLUMNS = [
    "TP2",
    "TP3",
    "H1",
    "DV_pressure",
    "Reservoirs",
    "Oil_temperature",
    "Motor_current",
    "COMP",
    "DV_eletric",
    "Towers",
    "MPG",
    "LPS",
    "Pressure_switch",
    "Oil_level",
    "Caudal_impulses",
]

INSERT_COLUMNS = ["source_row", "timestamp", *SENSOR_COLUMNS]
INSERT_SQL = f"""
    INSERT INTO raw_sensor_data ({', '.join(INSERT_COLUMNS)})
    VALUES ({', '.join('?' for _ in INSERT_COLUMNS)})
    ON CONFLICT(timestamp) DO NOTHING
"""


def connect() -> sqlite3.Connection:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(DB_FILE), timeout=30, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_schema() -> None:
    with connect() as connection:
        connection.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))


def seed_model_registry(connection: sqlite3.Connection) -> None:
    input_features = json.dumps(INSPECTION_CHANNELS)
    connection.execute(
        """
        INSERT INTO model_registry (
            model_version, model_name, model_type, purpose,
            train_start, train_end, validation_start, validation_end,
            test_start, test_end, input_window, input_features,
            decision_principle, output_meaning, limitation,
            connection_status, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(model_version) DO UPDATE SET
            model_name = excluded.model_name,
            model_type = excluded.model_type,
            purpose = excluded.purpose,
            train_start = excluded.train_start,
            train_end = excluded.train_end,
            validation_start = excluded.validation_start,
            validation_end = excluded.validation_end,
            test_start = excluded.test_start,
            test_end = excluded.test_end,
            input_window = excluded.input_window,
            input_features = excluded.input_features,
            decision_principle = excluded.decision_principle,
            output_meaning = excluded.output_meaning,
            limitation = excluded.limitation,
            connection_status = excluded.connection_status,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            "cnn-ae-v1",
            "CNN Autoencoder",
            "정상 패턴 학습 기반 시계열 이상탐지",
            "정상 운전 시계열과 다른 센서 변화 구간을 점검 후보로 찾습니다.",
            "2020-02-01 00:00:00",
            "2020-03-31 23:59:59",
            "2020-04-01 00:00:00",
            "2020-04-10 23:59:59",
            "2020-04-11 00:00:00",
            "2020-09-01 03:59:50",
            "연속 관측 60개 (약 10분)",
            input_features,
            f"정상 중심까지의 CNN 특징 거리를 백분위로 계산합니다. COMP 점검 시 {COMP_BONUS}점을 더합니다.",
            "점검이 필요한 이상 후보이며 고장 확정이나 고장 확률이 아닙니다.",
            "고장 사례가 4건뿐이고 운전 상태 변화가 이상으로 탐지될 수 있으므로 최종 판단은 엔지니어가 수행해야 합니다.",
            "connected",
        ),
    )


def _row_tuple(row: Dict[str, str]) -> Tuple[object, ...]:
    return (
        int(float(row.get("Unnamed: 0") or row.get("") or "0")),
        row["timestamp"],
        *(float(row[column]) for column in SENSOR_COLUMNS),
    )


def read_demo_rows(data_file: Path = DATA_FILE) -> Tuple[List[Tuple[object, ...]], List[Tuple[object, ...]]]:
    """Load dashboard history and one row to validate the replay source.

    The full replay range is deliberately left to ``iter_replay_rows`` so the
    remaining months of source data are never retained in memory at once.
    """
    if not data_file.exists():
        raise FileNotFoundError(f"MetroPT-3 CSV를 찾을 수 없습니다: {data_file}")

    history_rows: List[Tuple[object, ...]] = []
    replay_rows: List[Tuple[object, ...]] = []

    with data_file.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = {"timestamp", *SENSOR_COLUMNS} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"CSV 필수 컬럼 누락: {sorted(missing)}")

        for row in reader:
            timestamp = row["timestamp"]
            if timestamp < HISTORY_START:
                continue
            if timestamp < REPLAY_START:
                history_rows.append(_row_tuple(row))
                continue
            replay_rows.append(_row_tuple(row))
            break

    if not history_rows or not replay_rows:
        raise ValueError("지정한 시연 구간에서 데이터를 찾지 못했습니다.")
    return history_rows, replay_rows


def iter_replay_rows(data_file: Path = DATA_FILE, *, start: str = REPLAY_START,
                     end: str = REPLAY_END, after: str = "") -> Iterable[Tuple[object, ...]]:
    """Yield source rows continuously from the simulated live starting point.

    This intentionally streams the 208 MB CSV instead of loading the remaining
    months of sensor data into memory.
    """
    with data_file.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = {"timestamp", *SENSOR_COLUMNS} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"CSV 필수 컬럼 누락: {sorted(missing)}")

        for row in reader:
            timestamp = row["timestamp"]
            if timestamp < start or timestamp <= after:
                continue
            if timestamp > end:
                return
            yield _row_tuple(row)


def prepare_database(history_rows: Sequence[Tuple[object, ...]], *, reset: bool = False) -> None:
    initialize_schema()
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        seed_model_registry(connection)
        if reset:
            for table in ("inspection_schedule", "inspection_snapshots", "inspection_events", "inspection_readings", "inspection_checkpoint", "reports", "events", "anomaly_windows", "analysis_jobs", "raw_sensor_data"):
                connection.execute(f"DELETE FROM {table}")
        elif connection.execute("SELECT 1 FROM simulation_state WHERE id = 1").fetchone():
            latest = connection.execute("""
                SELECT as_of FROM inspection_snapshots WHERE completed=1 ORDER BY as_of DESC LIMIT 1
            """).fetchone()
            if latest and not connection.execute(
                "SELECT 1 FROM inspection_period_results WHERE as_of=?", (latest[0],)
            ).fetchone():
                save_period_result(connection, latest[0])
            missing = connection.execute("""SELECT s.as_of FROM inspection_snapshots s
                       LEFT JOIN inspection_event_batches b ON b.as_of=s.as_of
                       WHERE s.completed=1 AND b.as_of IS NULL ORDER BY s.as_of""").fetchall()
            for (target,) in missing:
                store_inspection_events(connection, target, inspection_period_start(connection, target))
            return
        connection.executemany(INSERT_SQL, history_rows)
        connection.execute(
            """
            INSERT INTO simulation_state (
                id, status, simulated_time, replay_start, replay_end,
                delay_seconds, rows_replayed, updated_at
            ) VALUES (1, 'ready', ?, ?, ?, ?, 0, CURRENT_TIMESTAMP)
            ON CONFLICT(id) DO UPDATE SET
                status = 'ready',
                simulated_time = excluded.simulated_time,
                replay_start = excluded.replay_start,
                replay_end = excluded.replay_end,
                delay_seconds = excluded.delay_seconds,
                rows_replayed = 0,
                updated_at = CURRENT_TIMESTAMP
            """,
            (REPLAY_START, REPLAY_START, REPLAY_END, REPLAY_DELAY_SECONDS),
        )


def restore_replay_state() -> None:
    """Restore the committed boundary for the time-ordered, single-APU stream."""
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        state = connection.execute("SELECT * FROM simulation_state WHERE id = 1").fetchone()
        start, end = state["replay_start"], state["replay_end"]
        if start == REPLAY_START:
            end = max(end, REPLAY_END)
        count, latest = connection.execute(
            "SELECT COUNT(*), MAX(timestamp) FROM raw_sensor_data WHERE timestamp BETWEEN ? AND ?",
            (start, end),
        ).fetchone()
        status = "paused" if count else "ready"
        if state["status"] == "complete" and end == state["replay_end"]:
            status = "complete"
        connection.execute(
            """UPDATE simulation_state SET status=?, simulated_time=?, rows_replayed=?,
               replay_end=?, delay_seconds=?, updated_at=CURRENT_TIMESTAMP WHERE id=1""",
            (status, latest or start, count, end, REPLAY_DELAY_SECONDS),
        )


def get_state() -> Dict[str, object]:
    with connect() as connection:
        row = connection.execute("SELECT * FROM simulation_state WHERE id = 1").fetchone()
        if row is None:
            raise RuntimeError("simulation_state가 초기화되지 않았습니다.")
        return dict(row)


def set_state(status: str) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE simulation_state SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = 1",
            (status,),
        )


INSPECTION_INTERVAL = timedelta(minutes=30)


def inspection_schedule(db):
    row = db.execute("SELECT next_due FROM inspection_schedule WHERE id=1").fetchone()
    return {"enabled": bool(row), "next_due": row[0] if row else None}


def set_inspection_schedule(enabled):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if enabled:
            now = db.execute("SELECT simulated_time FROM simulation_state WHERE id=1").fetchone()[0]
            due = datetime.fromisoformat(now) + INSPECTION_INTERVAL
            db.execute("INSERT OR IGNORE INTO inspection_schedule VALUES (1,?)", (str(due),))
        else:
            db.execute("DELETE FROM inspection_schedule WHERE id=1")
        return inspection_schedule(db)


def insert_replay_row(row: Tuple[object, ...], *, on_scheduled=None) -> bool:
    queued = False
    with connect() as connection:
        cursor = connection.execute(INSERT_SQL, row)
        inserted = cursor.rowcount == 1
        if inserted:
            connection.execute(
                """
                UPDATE simulation_state
                SET status = 'running', simulated_time = ?,
                    rows_replayed = rows_replayed + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = 1
                """,
                (row[1],),
            )
            schedule = inspection_schedule(connection)
            if schedule["enabled"] and schedule["next_due"] <= row[1]:
                due = datetime.fromisoformat(schedule["next_due"])
                current = datetime.fromisoformat(row[1])
                while due <= current:
                    connection.execute("INSERT OR IGNORE INTO inspection_snapshots(as_of) VALUES (?)",
                                       (str(due),))
                    connection.execute("INSERT OR IGNORE INTO scheduled_inspections(as_of, period_start) VALUES (?,?)",
                                       (str(due), str(due - INSPECTION_INTERVAL)))
                    due += INSPECTION_INTERVAL
                connection.execute("UPDATE inspection_schedule SET next_due=? WHERE id=1", (str(due),))
                queued = True
    if queued and on_scheduled:
        on_scheduled()
    return inserted


def get_dashboard() -> Dict[str, object]:
    with connect() as connection:
        connection.execute("BEGIN")
        state_row = connection.execute("SELECT * FROM simulation_state WHERE id = 1").fetchone()
        if state_row is None:
            raise RuntimeError("DB가 초기화되지 않았습니다.")
        state = dict(state_row)
        simulated_time = str(state["simulated_time"])

        latest_row = connection.execute(
            "SELECT * FROM raw_sensor_data WHERE timestamp <= ? ORDER BY timestamp DESC LIMIT 1",
            (simulated_time,),
        ).fetchone()
        total_rows = connection.execute(
            "SELECT COUNT(*) AS count FROM raw_sensor_data WHERE timestamp <= ?",
            (simulated_time,),
        ).fetchone()["count"]

        series_rows = connection.execute(
            """
            SELECT
                datetime((CAST(strftime('%s', timestamp) AS INTEGER) / 1800) * 1800, 'unixepoch') AS bucket,
                AVG(TP2) AS TP2,
                AVG(TP3) AS TP3,
                AVG(Oil_temperature) AS Oil_temperature,
                AVG(Motor_current) AS Motor_current
            FROM raw_sensor_data
            WHERE timestamp >= datetime(?, '-24 hours')
              AND timestamp <= ?
            GROUP BY bucket
            ORDER BY bucket
            """,
            (simulated_time, simulated_time),
        ).fetchall()

        inspection = inspection_status(connection)
        activity = [
            {
                "title": "DB 데이터 수신",
                "detail": f"최근 행 {latest_row['timestamp'] if latest_row else '-'}",
                "status": "수신" if latest_row else "대기",
            },
            {
                "title": "미래 데이터 차단",
                "detail": f"timestamp ≤ {simulated_time}",
                "status": "적용",
            },
            {
                "title": "AI 점검 구간 판정",
                "detail": inspection.get("as_of") or "AI 점검 실행으로 시작합니다.",
                "status": inspection.get("period_level") or "점검 대기",
            },
        ]

        return {
            "state": state,
            "latest": dict(latest_row) if latest_row else None,
            "total_rows": total_rows,
            "series": [dict(row) for row in series_rows],
            "activity": activity,
            "inspection": inspection,
            "rules": public_rules(),
            "schedule": inspection_schedule(connection),
        }


def get_model_card() -> Dict[str, object]:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM model_registry ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            raise RuntimeError("model_registry가 비어 있습니다.")
        result = dict(row)
        result["rules"] = public_rules()
        result["input_features"] = json.loads(str(result["input_features"]))
        return result


def snapshot_reading(db, target):
    row = db.execute("""
        SELECT r.* FROM inspection_snapshots s JOIN inspection_readings r
        ON r.timestamp=s.reading_time WHERE s.as_of=? AND s.completed=1
    """, (target,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    score = row["adjusted"]
    seconds = None if score is None else 0
    if score is not None and score >= WATCH_THRESHOLD:
        # A gap restarts the CNN window with a null score. Include the whole
        # current run, even when it starts before the report period.
        start = db.execute("""
            SELECT MIN(timestamp) FROM inspection_readings
            WHERE timestamp <= ? AND timestamp > COALESCE((
                SELECT timestamp FROM inspection_readings WHERE timestamp <= ?
                AND (adjusted IS NULL OR adjusted < ?) ORDER BY timestamp DESC LIMIT 1
            ), '')
        """, (row["timestamp"], row["timestamp"], WATCH_THRESHOLD)).fetchone()[0]
        seconds = int((datetime.fromisoformat(row["timestamp"]) - datetime.fromisoformat(start)).total_seconds())
    result["watch_seconds"] = seconds
    return result


def inspection_period_start(db, target):
    return db.execute("""
        SELECT COALESCE(
            (SELECT period_start FROM scheduled_inspections WHERE as_of=?),
            (SELECT MAX(as_of) FROM inspection_snapshots WHERE completed=1 AND as_of<?),
            (SELECT replay_start FROM simulation_state WHERE replay_start<=?),
            (SELECT MIN(timestamp) FROM inspection_readings WHERE timestamp<=?), ?)
    """, (target,) * 5).fetchone()[0]


def save_period_result(db, target, start=None):
    if start is None:
        start = inspection_period_start(db, target)
    level = interval_history(db, start, target, include_series=False)["period_level"]
    db.execute("INSERT OR REPLACE INTO inspection_period_results(as_of, period_level) VALUES (?,?)",
               (target, level))


def store_scored_batch(db, readings, context):
    """Commit scores and the resumable state in the caller's transaction."""
    db.executemany("""INSERT INTO inspection_readings
                   (timestamp,samples,cnn,adjusted,score_time,comp_check,level)
                   VALUES (?,?,?,?,?,?,?)""", readings)
    db.execute("""UPDATE inspection_checkpoint SET cursor=?, context=?, processed=processed+?
               WHERE id=1""", (readings[-1][0], json.dumps(context), len(readings)))


def finish_inspection(db, target):
    """Publish the snapshot and its period verdict atomically."""
    db.execute("""UPDATE inspection_snapshots SET completed=1, reading_time=(
               SELECT timestamp FROM inspection_readings WHERE timestamp<=?
               ORDER BY timestamp DESC LIMIT 1) WHERE as_of=?""", (target, target))
    start = inspection_period_start(db, target)
    store_inspection_events(db, target, start)
    save_period_result(db, target, start)


def inspection_status(connection):
    checkpoint = connection.execute("""
        SELECT c.phase, c.cursor, c.processed, c.error, s.as_of, p.period_level
        FROM inspection_checkpoint c CROSS JOIN inspection_snapshots s
        LEFT JOIN inspection_period_results p ON p.as_of=s.as_of
        WHERE c.phase != 'complete' OR s.completed=1
        ORDER BY s.completed, CASE WHEN s.completed=0 THEN s.as_of END,
                 s.as_of DESC LIMIT 1
    """).fetchone()
    if checkpoint is None:
        return {"phase": "idle"}
    result = dict(checkpoint)
    if result["phase"] == "complete":
        result["period_start"] = inspection_period_start(connection, result["as_of"])
        latest = snapshot_reading(connection, result["as_of"])
        if latest:
            result.update(latest)
    return result


def get_inspection_report(as_of=None):
    with connect() as db:
        db.execute("BEGIN")
        available = [row[0] for row in db.execute(
            "SELECT as_of FROM inspection_snapshots WHERE completed=1 ORDER BY as_of DESC")]
        if not available:
            return {"times": [], "series": [], "result": None, "evidence": [], "event_snapshots": []}
        target = as_of or available[0]
        if target not in available:
            raise KeyError(target)
        result = snapshot_reading(db, target)
        start = inspection_period_start(db, target)
        history = interval_history(db, start, target)
        latest = db.execute("""
            SELECT * FROM raw_sensor_data WHERE timestamp<=? ORDER BY timestamp DESC LIMIT 1
        """, (target,)).fetchone()
        return {"as_of": target, "times": available, "result": result, "period_start": start, "rules": public_rules(),
                "latest": dict(latest) if latest else None, **history,
                "event_snapshots": event_snapshots(db, target),
                "evidence": report_evidence(db, start, result["timestamp"] if result else None)}
