"""Receive a question scoped to an existing inspection report and optional score event."""
from database import report_scope_exists
from llm_settings import read_model_settings
from report_queries import ReportNotFound
from report_graph import report_graph


def receive_question(payload):
    if not isinstance(payload, dict):
        raise ValueError("질문과 점검 시각을 JSON 객체로 보내 주세요.")
    question = payload.get("question")
    as_of = payload.get("as_of")
    event_id = payload.get("event_id")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 2000:
        raise ValueError("질문은 1~2000자로 입력해 주세요.")
    if not isinstance(as_of, str) or not as_of.strip():
        raise ValueError("보고서 점검 시각이 필요합니다.")
    if event_id is not None and (not isinstance(event_id, str) or not event_id.strip()):
        raise ValueError("구간을 선택하거나 event_id를 null로 보내 주세요.")

    if not report_scope_exists(as_of, event_id):
        raise ReportNotFound("완료된 보고서 또는 해당 보고서에 저장된 구간을 찾을 수 없습니다.")
    return {"status": "received", "question": question.strip(), "as_of": as_of, "event_id": event_id}


def answer_question(payload):
    scope = receive_question(payload)
    settings = read_model_settings()
    result = report_graph.invoke(scope, context=settings)
    return {**scope, "status": result["status"], "answer": result["answer"], "source_event_id": result.get("source_event_id"),
            "source": result.get("source"), "provider": settings.provider, "model": settings.model}
