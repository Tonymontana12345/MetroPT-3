"""Score timers shared by inference and explanations of stored inspections."""
RULE_VERSION = "metropt-score-v1"
WATCH_THRESHOLD = 80
ALARM_THRESHOLD = 95
WATCH_SECONDS = 180
ALARM_SECONDS = 600
OBSERVE_RUNS = 3
COMP_BONUS = 10
COMP_FLAT_SECONDS = 600
COMP_MIN_FLIPS = 2
MAX_SCORE = 100


def public_rules():
    """Numeric inputs used by the report legend and chart."""
    return {
        "watch_threshold": WATCH_THRESHOLD, "alarm_threshold": ALARM_THRESHOLD,
        "watch_seconds": WATCH_SECONDS, "alarm_seconds": ALARM_SECONDS,
        "observe_runs": OBSERVE_RUNS, "comp_bonus": COMP_BONUS, "max_score": MAX_SCORE,
    }


def update_comp_check(ctx, values, comp, time, continuous):
    if continuous and values == ctx["previous"]:
        ctx["flips"] += int(comp != ctx["comp"])
    else:
        ctx.update(flat_start=time, flips=0)
    ctx.update(previous=values, comp=comp)
    return time - ctx["flat_start"] > COMP_FLAT_SECONDS and ctx["flips"] >= COMP_MIN_FLIPS


def adjusted_score(cnn, comp_check):
    if cnn is None:
        return None
    return min(float(MAX_SCORE), cnn + COMP_BONUS * comp_check)


def reading_level(ctx, adjusted, comp_check):
    if ctx["alarm"]:
        return "경보"
    if comp_check or ctx["watch"]:
        return "주의"
    return "정상" if adjusted is not None else None


def period_level(alerts, run_count, has_scores):
    levels = {alert["level"] for alert in alerts}
    if "경보" in levels:
        return "경보"
    if "주의" in levels:
        return "주의"
    if run_count >= OBSERVE_RUNS:
        return "관찰"
    return "정상" if has_scores else None


def update_score_timers(ctx, adjusted, t, new_score):
    for name, threshold in [('watch', WATCH_THRESHOLD), ('alarm', ALARM_THRESHOLD)]:
        start_key = name + '_start'
        if adjusted is None or adjusted < threshold:
            ctx[start_key], ctx[name] = None, False
            continue
        if ctx.get(start_key) is None:
            ctx[start_key] = t
        age = t - ctx[start_key]
        if new_score and (age >= WATCH_SECONDS if name == 'watch' else age > ALARM_SECONDS):
            ctx[name] = True
