"""Fixed April limits by valve state, and typical trends by time since transition."""
from collections import defaultdict
from datetime import datetime
from functools import lru_cache
from math import isfinite

import numpy as np

from config import DATA_FILE, INSPECTION_CHANNELS
from database import INSERT_COLUMNS, iter_replay_rows

REFERENCE_START = "2020-04-01 00:00:00"
REFERENCE_END = "2020-04-10 23:59:59"
PHASE_CAP_SECONDS = 600
MAX_GAP_SECONDS = 15
MIN_SAMPLES = 100
LOW_PCT, HIGH_PCT = 2.5, 97.5


def valve_state(row):
    flags = row["COMP"], row["DV_eletric"]
    if all(v in (0, 1) for v in flags):
        return f"{int(flags[0])}/{int(flags[1])}"
    return None


def operating_phases(rows):
    """Use only the observed past. A gap makes time since transition unknown."""
    previous_time = previous_flags = None
    observed_switch = False
    for row in rows:
        now = datetime.fromisoformat(row["timestamp"])
        flags = valve_state(row)
        if previous_time is None or not 0 < (now - previous_time).total_seconds() <= MAX_GAP_SECONDS:
            since, observed_switch = now, False
        elif flags != previous_flags:
            since, observed_switch = now, True
        elapsed = int((now - since).total_seconds())
        key = None
        if flags is not None and (observed_switch or elapsed >= PHASE_CAP_SECONDS):
            minute = min(elapsed, PHASE_CAP_SECONDS) // 60
            key = f"{flags}/{minute}"
        yield row, key
        previous_time, previous_flags = now, flags


@lru_cache(maxsize=1)
def reference_groups(path, file_version):
    # Include a short warm-up only to establish the state at midnight April 1.
    stream = iter_replay_rows(path, start="2020-03-31 23:49:45", end=REFERENCE_END)
    rows = (dict(zip(INSERT_COLUMNS, record)) for record in stream)
    by_state, by_phase = defaultdict(list), defaultdict(list)
    for row, phase in operating_phases(rows):
        state = valve_state(row)
        if state is None or row["timestamp"] < REFERENCE_START:
            continue
        values = [row[channel] for channel in INSPECTION_CHANNELS]
        if all(isfinite(v) for v in values):
            by_state[state].append(values)
            if phase is not None:
                by_phase[phase].append(values)
    result = {}
    for state, values in by_state.items():
        limits = {}
        if len(values) >= MIN_SAMPLES:
            low, high = np.percentile(values, [LOW_PCT, HIGH_PCT], axis=0).round(10)
            limits = {name: [float(a), float(b)] for name, a, b in zip(INSPECTION_CHANNELS, low, high)}
        result[state] = {"samples": len(values), "limits": limits}
    trends = {phase: dict(zip(INSPECTION_CHANNELS, np.median(values, axis=0).round(10).tolist()))
              for phase, values in by_phase.items() if len(values) >= MIN_SAMPLES}
    return result, trends


def oil_above_runs(observations):
    """Measure only spans between consecutive confirmed above-limit readings."""
    runs = []
    active = None
    previous = None
    for timestamp, excess in observations:
        now = datetime.fromisoformat(timestamp)
        if active:
            if not 0 < (now - previous).total_seconds() <= MAX_GAP_SECONDS:
                active["end_reason"] = "gap"
                active = None
            elif excess is None or excess <= 0:
                active["end_reason"] = "no_reference" if excess is None else "within_limit"
                active = None
        if excess is not None and excess > 0:
            if active is None:
                start = now
                active = {"start": timestamp, "last_above": timestamp, "samples": 1,
                          "observed_seconds": None, "max_above": excess,
                          "end_reason": "last_observation"}
                runs.append(active)
            else:
                active["last_above"] = timestamp
                active["samples"] += 1
                active["observed_seconds"] = int((now - start).total_seconds())
                active["max_above"] = max(active["max_above"], excess)
        previous = now
    longest = max((r["observed_seconds"] for r in runs if r["observed_seconds"] is not None),
                  default=None)
    return {"count": len(runs), "longest_observed_seconds": longest, "runs": runs}


def compare_readings(rows, event_start):
    message = None
    try:
        states, trends = reference_groups(DATA_FILE, DATA_FILE.stat().st_mtime_ns)
    except (OSError, ValueError, KeyError):
        states, trends = {}, {}
        message = "4월 기준 자료를 읽을 수 없습니다."
    phases = []
    used = {}
    oil_observations = []
    summary = {name: {"compared": 0, "above": 0, "below": 0, "max_above": 0, "max_below": 0}
               for name in INSPECTION_CHANNELS}
    for row, phase in operating_phases(rows):
        if row["timestamp"] < event_start:
            continue
        state = valve_state(row)
        key = phase or (f"{state}/?" if state else None)
        phases.append(key)
        group = states.get(state)
        if group and key not in used:
            used[key] = {**group, "median": trends.get(phase, {})}
        limits = group["limits"] if group else {}
        oil_excess = None
        for name, (low, high) in limits.items():
            value = round(row[name], 10)
            if name == "Oil_temperature":
                oil_excess = round(value - high, 10)
            stats = summary[name]
            stats["compared"] += 1
            if value > high:
                stats["above"] += 1
                stats["max_above"] = max(stats["max_above"], round(value - high, 10))
            elif value < low:
                stats["below"] += 1
                stats["max_below"] = max(stats["max_below"], round(low - value, 10))
        oil_observations.append((row["timestamp"], oil_excess))
    return {"method": "fixed_valve_state", "start": REFERENCE_START[:10], "end": REFERENCE_END[:10],
            "percentiles": [LOW_PCT, HIGH_PCT], "min_samples": MIN_SAMPLES,
            "phases": phases, "groups": used, "summary": summary, "message": message,
            "oil_above_runs": oil_above_runs(oil_observations)}
