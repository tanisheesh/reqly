"""Events still queued when the interpreter exits are shipped by the atexit
hook, on every supported Python (3.12 changed what may run at exit)."""

import subprocess
import sys
import textwrap
from pathlib import Path

SCRIPT = textwrap.dedent("""
    import gzip, http.server, json, sys, threading
    sys.path.insert(0, sys.argv[1])
    got = []

    class Collector(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            got.extend(json.loads(body)["events"])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")
            print("shipped", len(got), flush=True)

        def log_message(self, *args):
            pass

    # one thread, started now: a server that starts a thread per request
    # couldn't answer during interpreter shutdown, whatever the SDK does
    server = http.server.HTTPServer(("127.0.0.1", 0), Collector)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    from reqly.core.client import ReqlyClient
    from reqly.core.config import Config
    client = ReqlyClient(Config.resolve(
        service_name="exit", collector_url=f"http://127.0.0.1:{server.server_port}", api_key="k",
        sample_rate=1.0, flush_interval_seconds=60, max_batch_size=None, max_queue_size=None,
        ignore_routes=None, capture_request_body=None,
    ))
    client.record_request(method="GET", route="/x", status_code=200, duration_ms=1.0, error=False, error_type=None)
""")


def test_queued_events_ship_at_interpreter_exit():
    sdk_root = str(Path(__file__).resolve().parent.parent)
    done = subprocess.run([sys.executable, "-c", SCRIPT, sdk_root], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert "shipped 1" in done.stdout, done.stderr
