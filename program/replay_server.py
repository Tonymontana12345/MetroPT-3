from __future__ import annotations

import json
import threading
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlparse
from llm_settings import read_settings, save_settings

from config import (
    HTML_DIR,
    REPLAY_DELAY_SECONDS,
    SERVER_HOST,
    SERVER_PORT,
)
from inspection import Inspection
from event_sensors import CatalogUnavailable, get_event_sensors
from database import (
    get_dashboard,
    get_inspection_report,
    connect,
    get_model_card,
    get_state,
    insert_replay_row,
    set_inspection_schedule,
    inspection_schedule,
    iter_replay_rows,
    read_demo_rows,
    prepare_database,
    restore_replay_state,
    set_state,
)


class ReplayController:
    def __init__(
        self,
        history_rows: Sequence[Tuple[object, ...]],
    ) -> None:
        self.history_rows = list(history_rows)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        prepare_database(self.history_rows)
        restore_replay_state()
        self.inspection = Inspection()
        with connect() as db:
            db.execute("""UPDATE inspection_checkpoint SET phase='error', error='점검이 중단됐습니다. 점검을 다시 눌러 주세요.'
                       WHERE phase IN ('scanning', 'importing')""")

            auto_enabled = inspection_schedule(db)["enabled"]
        if auto_enabled:
            self.inspection.start_pending()

    def start(self) -> Dict[str, object]:
        with self._lock:
            state = get_state()
            if state["status"] == "complete" or (self._thread and self._thread.is_alive()):
                return state
            self._stop_event.clear()
            set_state("running")
            self._thread = threading.Thread(target=self._run, args=(state,), name="metropt-replay", daemon=True)
            self._thread.start()
        return get_state()

    def pause(self) -> Dict[str, object]:
        with self._lock:
            self._stop_worker()
            if get_state()["status"] != "complete":
                set_state("paused")
            return get_state()

    def reset(self) -> Dict[str, object]:
        with self._lock:
            self._stop_worker()
            self.inspection.stop()
            prepare_database(self.history_rows, reset=True)
            return get_state()

    def inspect(self):
        with self._lock:
            return self.inspection.start()

    def close(self):
        with self._lock:
            self._stop_worker()
            self.inspection.stop()

    def _stop_worker(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join()
            self._thread = None

    def _run(self, state) -> None:
        after = state["simulated_time"] if state["rows_replayed"] else ""
        try:
            for row in iter_replay_rows(start=state["replay_start"], end=state["replay_end"], after=after):
                if self._stop_event.is_set():
                    return
                if insert_replay_row(row, on_scheduled=self.inspection.start_pending) and self._stop_event.wait(REPLAY_DELAY_SECONDS):
                    return
            set_state("complete")
        except Exception:
            set_state("error")
            raise


class DashboardHandler(SimpleHTTPRequestHandler):
    controller: ReplayController

    def _send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, error: Exception) -> None:
        self._send_json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/api/llm-settings":
                if self._allow_settings():
                    self._send_json(read_settings())
                return
            if path == "/api/health":
                self._send_json({"status": "ok"})
                return
            if path == "/api/dashboard":
                self._send_json(get_dashboard())
                return
            if path == "/api/inspection-report":
                target = parse_qs(urlparse(self.path).query).get("as_of", [None])[0]
                try:
                    self._send_json(get_inspection_report(target))
                except KeyError:
                    self._send_json({"error": "해당 시각의 완료된 점검이 없습니다."}, HTTPStatus.NOT_FOUND)
                return
            if path == "/api/event-sensors":
                params = parse_qs(urlparse(self.path).query)
                try:
                    as_of, event_id = params["as_of"][0], params["event_id"][0]
                except KeyError:
                    self._send_json({"error": "점검 시각과 구간 ID가 필요합니다."}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    self._send_json(get_event_sensors(as_of, event_id))
                except KeyError:
                    self._send_json({"error": "해당 점검에 저장된 구간이 없습니다."}, HTTPStatus.NOT_FOUND)
                except CatalogUnavailable as error:
                    self._send_json({"error": str(error)}, HTTPStatus.SERVICE_UNAVAILABLE)
                return
            if path == "/api/model":
                self._send_json(get_model_card())
                return
            super().do_GET()
        except Exception as error:
            self._send_error_json(error)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/api/llm-settings":
                if not self._allow_settings():
                    return
                if self.headers.get_content_type() != "application/json":
                    self._send_json({"error": "JSON 요청이 필요합니다."}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 16384:
                        raise ValueError
                    payload = json.loads(self.rfile.read(size))
                except ValueError:
                    self._send_json({"error": "요청 형식을 확인하세요."}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    self._send_json(save_settings(payload))
                except ValueError as error:
                    self._send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
                return
            if path == "/api/replay/start":
                self._send_json(self.controller.start())
                return
            if path == "/api/replay/pause":
                self._send_json(self.controller.pause())
                return
            if path == "/api/replay/reset":
                self._send_json(self.controller.reset())
                return
            if path in ("/api/analysis/schedule/start", "/api/analysis/schedule/stop"):
                self._send_json(set_inspection_schedule(path.endswith("/start")))
                return
            if path == "/api/analysis":
                self._send_json(self.controller.inspect(), HTTPStatus.ACCEPTED)
                return
            self._send_json({"error": "지원하지 않는 API입니다."}, HTTPStatus.NOT_FOUND)
        except Exception as error:
            self._send_error_json(error)

    def _allow_settings(self) -> bool:
        host = self.headers.get("Host", "")
        port = self.server.server_port
        if host in (f"localhost:{port}", f"127.0.0.1:{port}") and self.headers.get("Origin") in (None, f"http://{host}"):
            return True
        self._send_json({"error": "로컬 대시보드에서 설정을 열어 주세요."}, HTTPStatus.FORBIDDEN)
        return False

    def log_message(self, format: str, *args: object) -> None:
        if urlparse(self.path).path == "/api/dashboard":
            return
        print(f"[{self.log_date_time_string()}] {format % args}")


def main() -> None:
    handler = partial(DashboardHandler, directory=str(HTML_DIR))

    server = ThreadingHTTPServer((SERVER_HOST, SERVER_PORT), handler)
    controller = None
    try:
        history_rows, _ = read_demo_rows()
        controller = ReplayController(history_rows)
        DashboardHandler.controller = controller
        print(f"MetroPT-3 시연 서버: http://{SERVER_HOST}:{SERVER_PORT}")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 종료합니다.")
    finally:
        if controller:
            controller.close()
        server.server_close()


if __name__ == "__main__":
    main()

