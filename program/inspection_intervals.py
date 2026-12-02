"""Identify contiguous score and alert intervals within one inspection period."""
from datetime import datetime

from score_rules import ACTIVE_RULES, period_level


class SignalRuns:
    """Contiguous active readings; a gap closes at the last observed time."""

    def __init__(self):
        self.active = None
        self.last_time = None
        self.finished = []

    def resume(self, start, last_time, level, *, continued=False):
        self.active = {"start": start, "continued": continued, "peak_level": level}
        self.last_time = last_time

    def segment(self, end, reason, closed_at=None):
        seconds = datetime.fromisoformat(end) - datetime.fromisoformat(self.active["start"])
        return dict(self.active, end=end, end_reason=reason, seconds=int(seconds.total_seconds()),
                    closed_at=closed_at)

    def observe(self, ts, on, level, *, gap, continued=False):
        if self.active and (gap or not on):
            end = self.last_time if gap else ts
            self.finished.append(self.segment(end, "gap" if gap else "ended", ts))
            self.active = None
        if on:
            if self.active is None:
                self.resume(ts, ts, level, continued=continued)
            elif level == "경보" or (level == "주의" and self.active["peak_level"] != "경보"):
                self.active["peak_level"] = level
        self.last_time = ts

    def segments(self):
        if self.active:
            return [*self.finished, self.segment(self.last_time, "last_observation")]
        return self.finished


def interval_history(db, start, end, *, include_series=True, rules=ACTIVE_RULES):
    columns = "timestamp, cnn, adjusted, level, samples"
    before = db.execute(f"""SELECT {columns} FROM inspection_readings WHERE timestamp<?
                            ORDER BY timestamp DESC LIMIT 1""", (start,)).fetchone()
    rows = db.execute(f"""SELECT {columns} FROM inspection_readings WHERE timestamp BETWEEN ? AND ?
                          ORDER BY timestamp""", (start, end))
    return summarize_interval(rows, before, start, include_series=include_series, rules=rules)


def summarize_interval(rows, before, start, *, include_series, rules=ACTIVE_RULES):
    """Use the saved readings and carry-in state for both verdicts and reports."""
    series, alerts = [], []
    score_runs = SignalRuns()
    active = None
    last_time = None
    has_scores = False

    def finish(segment, at, reason):
        segment["end"] = at
        segment["seconds"] = int((datetime.fromisoformat(at) -
                                  datetime.fromisoformat(segment["start"])).total_seconds())
        segment["end_reason"] = reason

    for row in rows:
        ts, cnn, adjusted, level, samples = row
        if last_time is None and before is not None and samples != 1:
            # Clip a state already in progress to the left edge of the graph.
            if ts > start and before["adjusted"] is not None and before["adjusted"] >= rules.watch_threshold:
                score_runs.resume(start, start, before["level"], continued=True)
            if before["level"] in ("주의", "경보") and (ts > start or level == before["level"]):
                active = {"level": before["level"], "start": start, "continued": True}
                alerts.append(active)
            if ts > start:
                has_scores = before["adjusted"] is not None
                if include_series:
                    series.append({"timestamp": start, "cnn": before["cnn"], "adjusted": before["adjusted"]})
        if samples == 1:
            if active:
                finish(active, last_time, "gap")
                active = None
        if active and active["level"] != level:
            finish(active, ts, "ended")
            active = None
        if not active and level in ("주의", "경보"):
            active = {"level": level, "start": ts, "continued": False}
            alerts.append(active)
        above = adjusted is not None and adjusted >= rules.watch_threshold
        score_runs.observe(ts, above, level, gap=samples == 1, continued=ts == start)
        last_time = ts
        has_scores = has_scores or adjusted is not None
        if include_series:
            series.append({"timestamp": ts, "cnn": cnn, "adjusted": adjusted})
    if active:
        finish(active, last_time, "last_observation")
    runs = score_runs.segments()

    carried_high = bool(runs and runs[0]["continued"])
    return {"series": series, "alerts": alerts, "above_80_runs": runs, "period_level": period_level(alerts, len(runs), has_scores, rules),
            "above_80_entries": len(runs) - int(carried_high),
            "above_80_carried": carried_high}
