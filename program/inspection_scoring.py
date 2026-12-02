"""Convert chronological sensor batches into scored readings. No database access."""
from datetime import datetime

import numpy as np

from score_rules import adjusted_score, reading_level, update_comp_check, update_score_timers

ORIGIN = datetime(2020, 1, 1)


def second(timestamp):
    return int((datetime.fromisoformat(timestamp) - ORIGIN).total_seconds())


def score_windows_for_batch(scorer, rows, ctx):
    # Only 59 observations from the previous batch can enter a new window.
    tail = ctx.get("tail", [])
    values = np.asarray(tail + [list(r[1:-1]) for r in rows], dtype=np.float64)
    seconds = [second(r[0]) for r in rows]
    count = ctx.get("count", 0)
    prev = ctx.get("seconds")
    counts = []
    window_ends = []
    for index, time in enumerate(seconds):
        if prev is None or time - prev > scorer.max_gap_seconds:
            count = 0
        count += 1
        counts.append(count)
        if count >= scorer.window_size and (count - scorer.window_size) % scorer.stride == 0:
            window_ends.append(index)
        prev = time

    scores = {}
    if window_ends:
        starts = np.asarray(window_ends) + len(tail) + 1 - scorer.window_size
        windows = values[starts[:, None] + np.arange(scorer.window_size)]
        scores = dict(zip(window_ends, scorer.score_windows(windows).tolist()))

    tail_length = min(count, scorer.window_size - 1)
    ctx.update(count=count, seconds=seconds[-1], tail=values[-tail_length:].tolist())
    return seconds, counts, scores


def process_rows(scorer, rows, ctx):
    """Apply window scores and rules in time order using the persisted checkpoint."""
    seconds, counts, scores = score_windows_for_batch(scorer, rows, ctx)
    output = []
    for index, (row, time, count) in enumerate(zip(rows, seconds, counts)):
        if count == 1:
            ctx.update(cnn=None, score_time=None, watch_start=None, alarm_start=None,
                       watch=False, alarm=False)
        comp_check = update_comp_check(ctx, list(row[1:-1]), row[-1], time, continuous=count > 1)
        new_score = index in scores
        if new_score:
            ctx.update(cnn=scores[index], score_time=row[0])
        cnn = ctx["cnn"]
        adjusted = adjusted_score(cnn, comp_check)
        update_score_timers(ctx, adjusted, time, new_score)
        level = reading_level(ctx, adjusted, comp_check)
        output.append((row[0], min(count, scorer.window_size), cnn, adjusted,
                       ctx["score_time"], int(comp_check), level))

    return output
