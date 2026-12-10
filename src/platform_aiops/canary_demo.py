"""Synthetic canary emits per-request revision/time/request-slot saturation signals."""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def server(revision: str, degraded: bool, port: int = 8080) -> ThreadingHTTPServer:
    lock = threading.Lock()
    active = 0

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal active
            with lock:
                active += 1
                saturation = min(active / 8, 1.0)
            try:
                status = (503 if degraded else 200) if self.path == "/pay" else 200
                if self.path not in {"/pay", "/healthz"}:
                    status = 404
                raw = json.dumps(
                    dict(
                        revision=revision,
                        observed_at=time.time(),
                        saturation=saturation,
                    )
                ).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            finally:
                with lock:
                    active -= 1

        def log_message(self, format: str, *args: object) -> None:
            return

    return ThreadingHTTPServer(("0.0.0.0", port), Handler)  # noqa: S104 - Cluster-only demo.


def main() -> None:
    instance = server(os.environ["REVISION"], os.environ.get("DEGRADED", "false") == "true")
    try:
        instance.serve_forever()
    finally:
        instance.server_close()


if __name__ == "__main__":
    main()
