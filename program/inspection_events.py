"""Persist signal identities and immutable evidence for completed inspections."""
from inspection_intervals import SignalRuns
from score_rules import RULE_VERSION, RULE_VERSIONS


def store_inspection_events(db, as_of, period_start, rule_version=RULE_VERSION):
    """Called within the transaction that publishes the inspection."""
    if db.execute("SELECT 1 FROM inspection_event_batches WHERE as_of=?", (as_of,)).fetchone():
        return
    reading_time = db.execute(
        "SELECT reading_time FROM inspection_snapshots WHERE as_of=? AND completed=1", (as_of,)
    ).fetchone()[0]
    previous = db.execute("""SELECT as_of, reading_time FROM inspection_event_batches
                             WHERE as_of<? ORDER BY as_of DESC LIMIT 1""", (as_of,)).fetchone()
    previous_reading = previous["reading_time"] if previous else None
    trackers = {"score_above_threshold": SignalRuns(), "comp_check": SignalRuns()}
    if previous_reading:
        # closed_at is when closure became known (possibly after a data gap).
        for event in db.execute("""SELECT kind, start_time FROM inspection_events
                WHERE start_time<=? AND (closed_at IS NULL OR closed_at>?)""",
                (previous_reading, previous["as_of"])):
            trackers[event["kind"]].resume(event["start_time"], previous_reading, None)

    if reading_time:
        rows = db.execute("""SELECT timestamp, adjusted, comp_check, samples FROM inspection_readings
                 WHERE timestamp>? AND timestamp<=? ORDER BY timestamp""",
                 (previous_reading or "", reading_time))
        for ts, adjusted, comp_check, samples in rows:
            above = adjusted is not None and adjusted >= RULE_VERSIONS[rule_version].watch_threshold
            trackers["score_above_threshold"].observe(ts, above, None, gap=samples == 1)
            trackers["comp_check"].observe(ts, bool(comp_check), None, gap=samples == 1)

    for kind, tracker in trackers.items():
        prefix = "SCORE" if kind == "score_above_threshold" else "COMP"
        for run in tracker.segments():
            stamp = run["start"].replace("-", "").replace(":", "").replace(" ", "T")
            event_id = f"EV-{prefix}-{stamp}"
            end = run["end"] if run["closed_at"] else None
            db.execute("""INSERT INTO inspection_events
                    (event_id,kind,start_time,end_time,closed_at,end_reason,updated_as_of)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(event_id) DO UPDATE SET end_time=excluded.end_time,
                    closed_at=excluded.closed_at, end_reason=excluded.end_reason,
                    updated_as_of=excluded.updated_as_of
                    WHERE excluded.updated_as_of>=inspection_events.updated_as_of""",
                    (event_id, kind, run["start"], end, run["closed_at"], run["end_reason"], as_of))

    db.execute("""INSERT INTO inspection_event_batches(as_of,reading_time,period_start,rule_version)
                  VALUES (?,?,?,?)""", (as_of, reading_time, period_start, rule_version))
    if reading_time:
        # A newer canonical closure must never leak into an older report.
        db.execute("""INSERT INTO inspection_event_snapshots
                (as_of,event_id,confirmed_until,duration_seconds,end_reason)
                SELECT ?,event_id,until_time,
                       CAST(strftime('%s',until_time) AS INTEGER)-CAST(strftime('%s',start_time) AS INTEGER),
                       reason
                FROM (SELECT event_id,start_time,
                             CASE WHEN closed_at<=? THEN end_time ELSE ? END AS until_time,
                             CASE WHEN closed_at<=? THEN end_reason ELSE 'last_observation' END AS reason
                      FROM inspection_events
                      WHERE start_time<=? AND (closed_at IS NULL OR closed_at>?))""",
                (as_of, as_of, reading_time, as_of, reading_time, period_start))


def event_snapshots(db, as_of):
    rows = db.execute("""SELECT s.event_id,e.kind,e.start_time,s.confirmed_until,s.duration_seconds,
                                s.end_reason,b.rule_version
                         FROM inspection_event_snapshots s JOIN inspection_events e USING(event_id)
                         JOIN inspection_event_batches b USING(as_of)
                         WHERE s.as_of=? ORDER BY e.start_time,e.kind""", (as_of,))
    return [dict(row) for row in rows]
