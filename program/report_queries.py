"""Read completed inspection snapshots. Callers own the SQLite connection."""
from datetime import datetime

from config import INSPECTION_CHANNELS

from inspection_evidence import report_evidence
from inspection_events import event_snapshots
from inspection_intervals import interval_history
from score_rules import ACTIVE_RULES, LEGACY_RULE_VERSION, RULE_VERSIONS, public_rules


class ReportNotFound(KeyError):
    """The selected completed report or event does not exist."""


def report_scope_exists(db, as_of, event_id):
    return db.execute("""
        SELECT 1 FROM inspection_snapshots AS report
        WHERE report.as_of=? AND report.completed=1 AND (? IS NULL OR EXISTS (
            SELECT 1 FROM inspection_event_snapshots AS snapshot
            JOIN inspection_events AS event USING (event_id)
            WHERE snapshot.as_of=report.as_of AND snapshot.event_id=?
              AND event.kind='score_above_threshold'
        ))
    """, (as_of, event_id, event_id)).fetchone() is not None


def snapshot_reading(db, target, rules=ACTIVE_RULES):
    row = db.execute("""
        SELECT r.* FROM inspection_snapshots s JOIN inspection_readings r
        ON r.timestamp=s.reading_time WHERE s.as_of=? AND s.completed=1
    """, (target,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    score = row["adjusted"]
    seconds = None if score is None else 0
    if score is not None and score >= rules.watch_threshold:
        # A gap restarts the CNN window with a null score. Include the whole
        # current run, even when it starts before the report period.
        start = db.execute("""
            SELECT MIN(timestamp) FROM inspection_readings
            WHERE timestamp <= ? AND timestamp > COALESCE((
                SELECT timestamp FROM inspection_readings WHERE timestamp <= ?
                AND (adjusted IS NULL OR adjusted < ?) ORDER BY timestamp DESC LIMIT 1
            ), '')
        """, (row["timestamp"], row["timestamp"], rules.watch_threshold)).fetchone()[0]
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


def report_period(db, target):
    row = db.execute("""
        SELECT b.period_start, b.rule_version, p.as_of AS saved, p.period_level
        FROM inspection_snapshots s LEFT JOIN inspection_event_batches b USING(as_of)
        LEFT JOIN inspection_period_results p USING(as_of) WHERE s.as_of=? AND s.completed=1
    """, (target,)).fetchone()
    if row is None:
        raise ReportNotFound("해당 시각의 완료된 점검이 없습니다.")
    start = row["period_start"] or inspection_period_start(db, target)
    version = row["rule_version"] or LEGACY_RULE_VERSION
    if version not in RULE_VERSIONS:
        raise RuntimeError(f"저장된 점검 규칙 버전을 찾을 수 없습니다: {version}")
    level = row["period_level"]
    if row["saved"] is None:
        level = interval_history(db, start, target, include_series=False,
                                 rules=RULE_VERSIONS[version])["period_level"]
    return {"period_start": start, "rule_version": version, "period_level": level}


def compare_previous_report(db, as_of):
    """Compare the selected completed inspection with its immediate predecessor."""
    db.execute("BEGIN")
    reports = db.execute("""
        SELECT s.as_of FROM inspection_snapshots s
        WHERE s.completed=1 AND s.as_of<=? ORDER BY s.as_of DESC LIMIT 2
    """, (as_of,)).fetchall()
    if not reports or reports[0]["as_of"] != as_of:
        raise ReportNotFound("해당 시각의 완료된 점검이 없습니다.")

    def snapshot(row):
        target = row["as_of"]
        level = report_period(db, target)["period_level"]
        runs = {run["event_id"]: run for run in event_snapshots(db, target)
                if run["kind"] == "score_above_threshold"}
        return {"as_of": target, "period_level": level, "above_80_count": len(runs)}, runs

    current, runs = snapshot(reports[0])
    if len(reports) == 1:
        return {"current": current, "previous": None}
    previous, prior_runs = snapshot(reports[1])

    new_starts = [run["start_time"] for run in runs.values() if run["start_time"] > previous["as_of"]]
    shared = []
    for event_id, run in runs.items():
        prior = prior_runs.get(event_id)
        if prior:
            shared.append({"event_id": event_id, "start_time": run["start_time"],
                           "previous_until": prior["confirmed_until"], "current_until": run["confirmed_until"],
                           "previous_seconds": prior["duration_seconds"], "current_seconds": run["duration_seconds"],
                           "added_seconds": run["duration_seconds"] - prior["duration_seconds"],
                           "end_reason": run["end_reason"]})
    return {"previous": previous, "current": current, "new_count": len(new_starts),
            "new_start_times": new_starts, "shared_events": shared}


def get_inspection_report(db, as_of=None):
    db.execute("BEGIN")
    available = [row[0] for row in db.execute(
        "SELECT as_of FROM inspection_snapshots WHERE completed=1 ORDER BY as_of DESC")]
    if not available:
        return {"times": [], "series": [], "result": None, "evidence": [], "event_snapshots": []}
    target = as_of or available[0]
    if target not in available:
        raise ReportNotFound("해당 시각의 완료된 점검이 없습니다.")
    period = report_period(db, target)
    start = period["period_start"]
    rules = RULE_VERSIONS[period["rule_version"]]
    result = snapshot_reading(db, target, rules)
    history = interval_history(db, start, target, rules=rules)
    latest = db.execute("""
        SELECT * FROM raw_sensor_data WHERE timestamp<=? ORDER BY timestamp DESC LIMIT 1
    """, (target,)).fetchone()
    return {"as_of": target, "times": available, "result": result, "rules": public_rules(rules),
            "latest": dict(latest) if latest else None, **history, **period,
            "event_snapshots": event_snapshots(db, target),
            "evidence": report_evidence(db, start, result["timestamp"] if result else None, rules)}


def event_observations(db, as_of, event_id, history_seconds):
    event = db.execute("""
        SELECT e.start_time, s.confirmed_until
        FROM inspection_event_snapshots s JOIN inspection_events e USING(event_id)
        JOIN inspection_snapshots i USING(as_of)
        WHERE s.as_of=? AND s.event_id=? AND i.completed=1
          AND e.kind='score_above_threshold' AND s.confirmed_until<=s.as_of
    """, (as_of, event_id)).fetchone()
    if event is None:
        raise ReportNotFound("해당 점검에 저장된 구간이 없습니다.")
    columns = ", ".join(INSPECTION_CHANNELS)
    rows = db.execute(f"""SELECT timestamp, {columns}, COMP, DV_eletric FROM raw_sensor_data
                          WHERE timestamp BETWEEN datetime(?, ?) AND ? ORDER BY timestamp""",
                      (event["start_time"], f"-{history_seconds} seconds", event["confirmed_until"]))
    history = [dict(row) for row in rows]
    return dict(event), history
