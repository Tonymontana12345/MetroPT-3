"""LangGraph tools for the selected MetroPT-3 report."""
from typing import Annotated, Any

from langchain_core.tools import ToolException, tool
from langgraph.prebuilt import ToolNode

from database import compare_previous_report, get_inspection_report
from report_queries import ReportNotFound
from event_sensors import CatalogUnavailable, get_event_sensors


REPORT_TOOLS = []


def report_tool(function):
    registered = tool(function)
    REPORT_TOOLS.append(registered)
    return registered


@report_tool
def get_report_verdict(
    as_of: Annotated[str, "선택한 완료 보고서의 점검 시각 (YYYY-MM-DD HH:MM:SS)"],
) -> dict[str, Any]:
    """선택한 점검의 구간 판정과 근거(80점 이상 구간 수, 주의·경보 구간과 진입 사유)를 조회한다."""
    if not as_of.strip():
        raise ToolException("조회할 보고서 시각이 필요합니다.")
    try:
        report = get_inspection_report(as_of)
    except ReportNotFound as error:
        raise ToolException("해당 시각의 완료된 점검이 없습니다.") from error
    if report.get("as_of") != as_of:
        raise ToolException("해당 시각의 완료된 점검이 없습니다.")
    return {
        "as_of": as_of,
        "period_start": report["period_start"],
        "period_level": report["period_level"],
        "last_observation": report["result"],
        "above_80_count": len(report["above_80_runs"]),
        "above_80_runs": report["above_80_runs"],
        "rules": report["rules"],
        "alerts": report["alerts"],
        "evidence": report["evidence"],
    }


@report_tool
def get_report_comparison(
    as_of: Annotated[str, "선택한 완료 보고서의 점검 시각 (YYYY-MM-DD HH:MM:SS)"],
) -> dict[str, Any]:
    """직전 완료 점검과 구간 판정, 새 80점 이상 구간 수, 동일 이벤트의 누적 지속시간 차이를 비교한다."""
    try:
        return compare_previous_report(as_of)
    except ReportNotFound as error:
        raise ToolException("비교할 완료 보고서를 찾을 수 없습니다.") from error


@report_tool
def get_sensor_evidence(
    as_of: Annotated[str, "선택한 보고서의 점검 시각 (YYYY-MM-DD HH:MM:SS)"],
    event_id: Annotated[str, "그 보고서에서 선택한 구간의 저장된 event_id"],
) -> dict[str, Any]:
    """점검 당시 네 센서의 실측값, 정상 범위 이탈량과 오일 온도의 연속 상한 초과 구간을 조회한다."""
    try:
        return get_event_sensors(as_of, event_id)
    except ReportNotFound as error:
        raise ToolException("해당 점검에 저장된 구간이 없습니다.") from error
    except CatalogUnavailable as error:
        raise ToolException(str(error)) from error


sensor_evidence_node = ToolNode([get_sensor_evidence], handle_tool_errors=ToolException)
report_tools_node = ToolNode(REPORT_TOOLS, handle_tool_errors=ToolException)
