"""Score timers shared by inference and explanations of stored inspections."""
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ScoreRules:
    watch_threshold: int
    alarm_threshold: int
    watch_seconds: int
    alarm_seconds: int
    observe_runs: int
    comp_bonus: int
    max_score: int


LEGACY_RULE_VERSION = "metropt-score-v1"
RULE_VERSION = LEGACY_RULE_VERSION
RULE_VERSIONS = {
    "metropt-score-v1": ScoreRules(watch_threshold=80, alarm_threshold=95, watch_seconds=180,
                                  alarm_seconds=600, observe_runs=3, comp_bonus=10, max_score=100),
}
ACTIVE_RULES = RULE_VERSIONS[RULE_VERSION]
WATCH_THRESHOLD = ACTIVE_RULES.watch_threshold
ALARM_THRESHOLD = ACTIVE_RULES.alarm_threshold
WATCH_SECONDS = ACTIVE_RULES.watch_seconds
ALARM_SECONDS = ACTIVE_RULES.alarm_seconds
OBSERVE_RUNS = ACTIVE_RULES.observe_runs
COMP_BONUS = ACTIVE_RULES.comp_bonus
COMP_FLAT_SECONDS = 600
COMP_MIN_FLIPS = 2
MAX_SCORE = ACTIVE_RULES.max_score


def public_rules(rules=ACTIVE_RULES):
    return asdict(rules)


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


def period_level(alerts, run_count, has_scores, rules=ACTIVE_RULES):
    levels = {alert["level"] for alert in alerts}
    if "경보" in levels:
        return "경보"
    if "주의" in levels:
        return "주의"
    if run_count >= rules.observe_runs:
        return "관찰"
    return "정상" if has_scores else None


def update_score_timers(ctx, adjusted, t, new_score, rules=ACTIVE_RULES):
    for name, threshold in [('watch', rules.watch_threshold), ('alarm', rules.alarm_threshold)]:
        start_key = name + '_start'
        if adjusted is None or adjusted < threshold:
            ctx[start_key], ctx[name] = None, False
            continue
        if ctx.get(start_key) is None:
            ctx[start_key] = t
        age = t - ctx[start_key]
        if new_score and (age >= rules.watch_seconds if name == 'watch' else age > rules.alarm_seconds):
            ctx[name] = True
