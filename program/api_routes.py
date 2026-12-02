"""Public dashboard API. Register a method/path and its application operation here."""
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus

from database import compare_previous_report, get_dashboard, get_inspection_report, get_model_card, set_inspection_schedule
from event_sensors import get_event_sensors
from llm_settings import read_settings, save_settings
from report_chat import answer_question


@dataclass(frozen=True)
class Route:
    handle: Callable
    local_only: bool = False
    json_body: bool = False
    status: HTTPStatus = HTTPStatus.OK


def comparison(controller, query):
    if not query.get("as_of"):
        raise ValueError("비교할 보고서 시각이 필요합니다.")
    return compare_previous_report(query["as_of"])


def event_sensors(controller, query):
    if not query.get("as_of") or not query.get("event_id"):
        raise ValueError("점검 시각과 구간 ID가 필요합니다.")
    return get_event_sensors(query["as_of"], query["event_id"])


ROUTES = {
    ("GET", "/api/health"): Route(lambda _controller, _query: {"status": "ok"}),
    ("GET", "/api/dashboard"): Route(lambda _controller, _query: get_dashboard()),
    ("GET", "/api/model"): Route(lambda _controller, _query: get_model_card()),
    ("GET", "/api/inspection-report"): Route(lambda _, query: get_inspection_report(query.get("as_of"))),
    ("GET", "/api/report-comparison"): Route(comparison),
    ("GET", "/api/event-sensors"): Route(event_sensors),
    ("GET", "/api/llm-settings"): Route(lambda _controller, _query: read_settings(), local_only=True),
    ("POST", "/api/llm-settings"): Route(lambda _, body: save_settings(body), local_only=True, json_body=True),
    ("POST", "/api/report-chat"): Route(lambda _, body: answer_question(body), local_only=True, json_body=True),
    ("POST", "/api/replay/start"): Route(lambda controller, _: controller.start()),
    ("POST", "/api/replay/pause"): Route(lambda controller, _: controller.pause()),
    ("POST", "/api/replay/reset"): Route(lambda controller, _: controller.reset()),
    ("POST", "/api/analysis"): Route(lambda controller, _: controller.inspect(), status=HTTPStatus.ACCEPTED),
    ("POST", "/api/analysis/schedule/start"): Route(lambda _controller, _query: set_inspection_schedule(True)),
    ("POST", "/api/analysis/schedule/stop"): Route(lambda _controller, _query: set_inspection_schedule(False)),
}
