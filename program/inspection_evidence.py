"""Explain entries into stored alert levels, including runs beginning before the chart."""
from datetime import datetime, timedelta

from inspection_intervals import interval_history  # Preserve the original import path.
from score_rules import ACTIVE_RULES, update_score_timers


def comp_evidence(db, timestamp):
    rows = db.execute("""
        SELECT timestamp, TP2, Motor_current, Oil_temperature, DV_pressure, COMP
        FROM raw_sensor_data WHERE timestamp BETWEEN '2020-04-11' AND ?
        ORDER BY timestamp DESC
    """, (timestamp,))
    first = previous = next(rows)
    flips = 0
    for row in rows:
        gap = datetime.fromisoformat(previous[0]) - datetime.fromisoformat(row[0])
        if gap > timedelta(seconds=15) or row[1:5] != first[1:5]:
            break
        flips += int(row[5] != previous[5])
        previous = row
    duration = datetime.fromisoformat(timestamp) - datetime.fromisoformat(previous[0])
    return {'start': previous[0], 'seconds': int(duration.total_seconds()), 'flips': flips}


def report_evidence(db, chart_start, reading_time, rules=ACTIVE_RULES):
    if not reading_time:
        return []
    # Both timers and the displayed alert are clear at this boundary. Walk back
    # past the visible period so that the evidence includes the actual entry.
    anchor = db.execute("""
        SELECT timestamp FROM inspection_readings WHERE timestamp < ? AND
          (samples=1 OR (comp_check=0 AND (adjusted IS NULL OR adjusted<?)))
        ORDER BY timestamp DESC LIMIT 1
    """, (chart_start, rules.watch_threshold)).fetchone()
    rows = db.execute("""
        SELECT timestamp, samples, level, cnn, adjusted, score_time, comp_check
        FROM inspection_readings WHERE timestamp>=? AND timestamp<=? ORDER BY timestamp
    """, (anchor[0] if anchor else '', reading_time))
    events, timers, ranges = [], {}, {}
    previous_level = None
    for row in rows:
        ts, samples, level, cnn, adjusted, score_time, check = row
        time = datetime.fromisoformat(ts)
        t = int((time - datetime(2020, 1, 1)).total_seconds())
        if samples == 1:
            timers.clear()
            ranges.clear()
            previous_level = None
        update_score_timers(timers, adjusted, t, ts == score_time, rules)
        for name in ('watch', 'alarm'):
            start = timers.get(name + '_start')
            if start is None:
                continue
            if start == t:
                ranges[name] = {'start': ts, 'cnn_min': cnn, 'cnn_max': cnn,
                                'adjusted_min': adjusted, 'adjusted_max': adjusted}
            span = ranges[name]
            span['cnn_min'] = min(span['cnn_min'], cnn)
            span['cnn_max'] = max(span['cnn_max'], cnn)
            span['adjusted_min'] = min(span['adjusted_min'], adjusted)
            span['adjusted_max'] = max(span['adjusted_max'], adjusted)
        if level in ('주의', '경보'):
            if level != previous_level:
                name = 'alarm' if level == '경보' else 'watch'
                score = None
                if timers.get(name):
                    score = dict(ranges[name], threshold=rules.alarm_threshold if name == 'alarm' else rules.watch_threshold,
                                 seconds=t - timers[name + '_start'])
                events.append({'level': level, 'previous_level': previous_level, 'start': ts,
                               'score': score, 'cnn': cnn, 'adjusted': adjusted,
                               'comp_check': bool(check)})
            events[-1]['last'] = ts
        previous_level = level

    visible = [e for e in events if e['last'] >= chart_start]
    for event in visible:
        if event['comp_check']:
            event['comp'] = comp_evidence(db, event['start'])
    return visible
