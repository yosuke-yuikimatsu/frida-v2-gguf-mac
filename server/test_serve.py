"""Self-check of serve.py without a model: `python server/test_serve.py`.

This file doubles as a fake llama-server: started with `--port` it serves /health.
"""
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import serve


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


def fake_server(argv):
    if "broken" in argv[argv.index("-m") + 1]:
        sys.exit("boom: cannot load model")
    HTTPServer(("127.0.0.1", int(argv[argv.index("--port") + 1])), Health).serve_forever()


def main():
    # llama-server is a binary; this fake is a script, so run it through the interpreter.
    popen = subprocess.Popen
    serve.subprocess.Popen = lambda cmd, **kw: popen([sys.executable, *cmd], **kw)
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp) / "state"
        (Path(tmp) / serve.GGUF_FILE).write_bytes(b"")
        (Path(tmp) / "broken.gguf").write_bytes(b"")
        opts = dict(server_bin=__file__, state_dir=state)

        server = serve.start(tmp, slots=3, **opts)              # a folder holding the GGUF
        process = server.process
        assert (state / "server.pid").read_text() == str(process.pid)
        try:
            serve.start(tmp, **opts)
            raise AssertionError("a second server was started")
        except RuntimeError as error:
            assert "already running" in str(error), error
        server.stop()
        server.stop()                                           # idempotent
        assert process.poll() is not None, "stop() left the server running"
        assert not (state / "server.pid").exists()

        with serve.start(tmp, **opts) as again:                 # the pid file was released
            assert again.url.startswith("http://127.0.0.1:"), again.url

        try:
            serve.start(Path(tmp) / "broken.gguf", startup_timeout=30, **opts)
            raise AssertionError("a server that died on start was reported ready")
        except RuntimeError as error:
            assert "exited with code 1" in str(error) and "boom" in str(error), error
        try:
            serve.start(tmp, server_bin=Path(tmp) / "no-such-server", state_dir=state)
            raise AssertionError("a missing server binary was accepted")
        except FileNotFoundError:
            pass
    print("OK")


if __name__ == "__main__":
    fake_server(sys.argv) if "--port" in sys.argv else main()
