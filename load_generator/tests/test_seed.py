"""The demo seeding: a valid OpenAPI document, and a collector that refuses
or drops the connection never stops the load generator."""

import re
import socket
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import seed  # noqa: E402

ROUTES = [("/users/{id}", "GET", 40, 120, 0.01), ("/auth/logout", "POST", 10, 30, 0.0)]


def test_every_path_template_is_declared_as_a_path_parameter():
    spec = seed.demo_openapi_spec("demo", ROUTES)
    for path, operations in spec["paths"].items():
        names = set(re.findall(r"{([^}]+)}", path))
        for operation in operations.values():
            declared = {p["name"] for p in operation.get("parameters", []) if p["in"] == "path"}
            assert declared == names, (path, declared)
            assert all(p["required"] for p in operation.get("parameters", []))


def test_the_spec_still_drifts_on_purpose():
    paths = seed.demo_openapi_spec("demo", ROUTES)["paths"]
    assert "/auth/logout" not in paths  # undocumented
    assert "delete" in paths["/users/{user_id}"] and "/reports/legacy" in paths  # dead


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_an_unreachable_collector_is_a_warning_not_a_crash(caplog):
    url = f"http://127.0.0.1:{_closed_port()}"
    seed.seed_slos(url, "k")
    seed.seed_openapi(url, "k", ["demo"], ROUTES)
    assert [r.levelname for r in caplog.records] == ["WARNING", "WARNING"]


def test_a_connection_dropped_mid_answer_is_a_warning_not_a_crash(caplog):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()

    def drop():
        conn, _ = server.accept()
        conn.recv(65536)
        conn.close()  # no answer at all

    threading.Thread(target=drop, daemon=True).start()
    seed.seed_slos(f"http://127.0.0.1:{server.getsockname()[1]}", "k")
    server.close()
    assert [r.levelname for r in caplog.records] == ["WARNING"]
