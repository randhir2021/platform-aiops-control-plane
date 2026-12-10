"""Disposable synthetic fault target. Never deployed over the original demo services."""

from __future__ import annotations

import json
import os
import queue
import socket
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODES = {"healthy", "oom_killed", "db_pool_exhaustion", "latency_spike", "dns_block"}


def server(mode: str, host: str = "0.0.0.0", port: int = 8080) -> ThreadingHTTPServer:  # noqa: S104
    if mode not in MODES:
        raise ValueError("Unknown fixture mode")
    pool: queue.Queue[sqlite3.Connection] = queue.Queue(maxsize=2)
    connections = [sqlite3.connect(":memory:", check_same_thread=False) for _ in range(2)]
    for connection in connections:
        pool.put(connection)
    held = [pool.get(), pool.get()] if mode == "db_pool_exhaustion" else []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            started = time.monotonic()
            status, diagnostic = 200, "request completed"
            if self.path == "/checkout":
                if mode == "oom_killed":
                    # Exceeds only this disposable container's 48Mi cgroup limit.
                    allocation = bytearray(256 * 1024 * 1024)
                    allocation[0] = 1
                elif mode == "latency_spike":
                    time.sleep(0.8)
                elif mode == "dns_block":
                    try:
                        socket.getaddrinfo("payment.platform-aiops.svc.cluster.local", 8080)
                    except socket.gaierror:
                        status, diagnostic = (
                            503,
                            "DNS resolution failed: temporary name lookup failure",
                        )
                else:
                    try:
                        lease = pool.get(timeout=0.05)
                    except queue.Empty:
                        status = 503
                        diagnostic = (
                            "database connection pool acquisition timed out; "
                            f"capacity=2 active={len(held)}"
                        )
                    else:
                        try:
                            lease.execute("SELECT 1").fetchone()
                        finally:
                            pool.put(lease)
                duration = (time.monotonic() - started) * 1000
                if status == 200 and duration >= 200:
                    diagnostic = "request latency exceeded 200ms budget"
                print(
                    json.dumps(
                        {
                            "event": "request.completed",
                            "status": status,
                            "duration_ms": round(duration, 3),
                            "message": diagnostic,
                        }
                    ),
                    flush=True,
                )
            elif self.path != "/healthz":
                status = 404
            raw = json.dumps({"status": status}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: object) -> None:
            return

    class FixtureServer(ThreadingHTTPServer):
        def server_close(self) -> None:
            super().server_close()
            for connection in connections:
                connection.close()

    return FixtureServer((host, port), Handler)


def main() -> None:
    instance = server(os.environ.get("EVAL_MODE", "healthy"))
    try:
        instance.serve_forever()
    finally:
        instance.server_close()


if __name__ == "__main__":
    main()
