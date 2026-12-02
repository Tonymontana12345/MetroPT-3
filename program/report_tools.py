"""LangGraph tools for the selected MetroPT-3 report."""
import json
from typing import Annotated
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from langchain_core.tools import ToolException, tool
from langgraph.prebuilt import ToolNode

from config import SERVER_HOST, SERVER_PORT


@tool
def get_sensor_evidence(
    as_of: Annotated[str, "선택한 보고서의 점검 시각 (YYYY-MM-DD HH:MM:SS)"],
    event_id: Annotated[str, "그 보고서에서 선택한 구간의 저장된 event_id"],
) -> dict:
    """지정한 점검 당시의 센서 실측값, 단위, 유사 운전 상태별 정상 범위와 이탈 집계를 조회한다."""
    query = urlencode({"as_of": as_of, "event_id": event_id})
    endpoint = f"http://{SERVER_HOST}:{SERVER_PORT}/api/event-sensors"
    try:
        with urlopen(f"{endpoint}?{query}", timeout=15) as response:
            return json.load(response)
    except HTTPError as error:
        with error:
            try:
                detail = json.load(error)["error"]
            except (ValueError, KeyError, TypeError):
                detail = "센서 근거 API 응답을 확인해 주세요."
        raise ToolException(f"센서 근거 조회 실패 (HTTP {error.code}): {detail}") from error
    except (URLError, TimeoutError) as error:
        raise ToolException("로컬 센서 근거 API에 연결할 수 없습니다. 시연 서버 상태를 확인해 주세요.") from error


sensor_evidence_node = ToolNode([get_sensor_evidence], handle_tool_errors=ToolException)
