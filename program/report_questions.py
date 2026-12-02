"""Register report questions here: scope, evidence tool, facts and answer style."""
from collections.abc import Callable
from dataclasses import dataclass

from langchain_core.tools import BaseTool
from report_tools import get_report_comparison, get_report_verdict, get_sensor_evidence


def comparison_facts(report):
    previous = report["previous"]
    source = f"직전 점검 비교 · {previous['as_of']}" if previous else "첫 완료 점검"
    return report, source


def verdict_facts(report):
    facts = {key: report[key] for key in ("as_of", "period_start", "period_level", "above_80_count", "rules")}
    facts["first_entry_at_period_level"] = next(
        (entry for entry in report["evidence"] if entry["level"] == report["period_level"]), None)
    return facts, "보고서 구간 판정"


def sensor_context(sensor):
    ref = sensor["reference"]
    facts = {key: sensor[key] for key in ("as_of", "event_id", "start_time", "confirmed_until")}
    facts.update(reference_period=[ref["start"], ref["end"]], percentiles=ref["percentiles"],
                 reference_method=ref["method"], reference_message=ref["message"],
                 observation_count=len(sensor["readings"]))
    return facts


def range_facts(sensor):
    facts = sensor_context(sensor)
    stats = sensor["reference"]["summary"]
    facts["sensors"] = [{**channel, **stats[channel["column"]]} for channel in sensor["channels"]]
    return facts, "선택 구간의 네 센서와 정상 범위"


def oil_facts(sensor):
    facts = sensor_context(sensor)
    ref = sensor["reference"]
    runs = ref["oil_above_runs"]["runs"]
    facts.update(oil=ref["summary"]["Oil_temperature"], unit="°C", run_count=len(runs),
                 peak_run=max(runs, key=lambda run: run["max_above"], default=None),
                 longest_run=max((r for r in runs if r["observed_seconds"] is not None),
                                 key=lambda run: run["observed_seconds"], default=None))
    return facts, "선택 구간의 오일 온도 상한 초과 관측"


def sensor_range_answer(facts):
    """Render the chart's counts directly so a summary cannot omit an excursion."""
    sensors = sorted(facts["sensors"], key=lambda s: s["above"] + s["below"], reverse=True)
    outside = sum(1 for s in sensors if s["above"] or s["below"])
    lines = [f"비교 가능한 관측에서 정상 범위를 벗어난 센서는 {outside}개입니다."]
    if not any(s["compared"] for s in sensors):
        return facts["reference_message"] or "이 구간에는 정상 범위와 비교할 수 있는 관측이 없습니다."
    for s in sensors:
        name = f"{s['label']} ({s['column']})"
        if not s["compared"]:
            lines.append(f"• {name} — 비교 가능한 관측 없음")
            continue
        details = []
        if s["above"]:
            details.append(f"상한 초과 {s['above']}건 (최대 +{s['max_above']} {s['unit']})")
        if s["below"]:
            details.append(f"하한 미달 {s['below']}건 (최대 −{s['max_below']} {s['unit']})")
        summary = ', '.join(details) or "이탈 0건"
        lines.append(f"• {name} — 비교 {s['compared']}건 중 {summary}")
    return "\n".join(lines)


@dataclass(frozen=True)
class QuestionType:
    title: str
    description: str
    tool: BaseTool
    prepare: Callable
    needs_event: bool = False
    render: Callable | None = None
    instructions: str = ""


QUESTIONS = {
    "verdict": QuestionType("점검 판정과 이유", "이번 점검 결과, 판정 단계 또는 진입 사유.",
                            get_report_verdict, verdict_facts),
    "compare": QuestionType("직전 점검과의 차이", "직전 완료 점검과 비교한 판정 변화와 새로 시작하거나 이어진 구간.",
                            get_report_comparison, comparison_facts,
                            instructions="이전·현재 판정과 시각, new_count, 공통 event_id의 누적시간과 added_seconds를 구분하세요. "
                                         "previous가 null이면 첫 완료 점검입니다."),
    "sensors": QuestionType("센서별 범위 이탈", "선택 구간에서 정상 범위를 벗어난 센서나 센서별 이탈량.",
                            get_sensor_evidence, range_facts, needs_event=True, render=sensor_range_answer),
    "oil": QuestionType("오일 온도 상한 초과", "선택 구간의 오일 온도 상한 초과량, 시각 또는 지속시간.",
                        get_sensor_evidence, oil_facts, needs_event=True,
                        instructions="max_above는 최대 초과량(°C), observed_seconds는 연속 관측 사이 시간입니다. "
                                     "한 건이면 지속시간 미확인입니다. 최대 초과량이 내내 유지됐다고 쓰지 마세요."),
}
