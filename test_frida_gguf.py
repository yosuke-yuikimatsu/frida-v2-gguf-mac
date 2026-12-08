"""Self-check of frida_gguf without the model: `python test_frida_gguf.py`.

This file doubles as a fake llama-server: started with `--port`, it serves
/health and /v1/systemone and echoes each question back as its answer.
"""
import json
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import frida_gguf
from frida_gguf import GgufJudge, RequestError


class Fake(BaseHTTPRequestHandler):
    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200, {"status": "ok"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if any(q.get("type") != "noul" and len(q.get("criteria") or ()) < 2 for q in body["questions"].values()):
            return self.reply(400, {"error": {"code": 400, "message": "questions.q: too few options",
                                              "type": "invalid_request_error"}})
        self.reply(200, {"answers": {k: {"echo": q, "state": body["state"]} for k, q in body["questions"].items()},
                         "usage": {"input_tokens": 1, "output_tokens": 0}})

    def log_message(self, *args):
        pass


def serve(argv):
    if "broken" in argv[argv.index("-m") + 1]:
        sys.exit("boom: cannot load model")
    HTTPServer(("127.0.0.1", int(argv[argv.index("--port") + 1])), Fake).serve_forever()


def main():
    # llama-server is a binary; this fake is a script, so run it through the interpreter.
    popen = subprocess.Popen
    frida_gguf.subprocess.Popen = lambda cmd, **kw: popen([sys.executable, *cmd], **kw)

    with tempfile.TemporaryDirectory() as tmp:
        model = Path(tmp) / frida_gguf.GGUF_FILE
        model.write_bytes(b"")
        judge = GgufJudge.from_pretrained(tmp, server_bin=__file__, slots=3)     # a folder with the GGUF
        process = judge.process
        with judge:
            cases = [
                (judge.choice("s", "i", {"a": "A", "b": "B"}), "choice", {"a": "A", "b": "B"}),
                (judge.score("s", "i", ["low", "high"]), "score", ["low", "high"]),
                (judge.noul("s", "i"), "noul", None),
                (judge.ranking("s", "i", ["x", "y"]), "ranking", ["x", "y"]),
            ]
            for answer, kind, criteria in cases:
                assert answer == {"state": "s", "echo": {"type": kind, "instructions": "i",
                                                         "criteria": criteria}}, answer
            assert set(judge({"state": 1, "questions": {"one": {"type": "noul", "instructions": "i"},
                                                        "two": {"type": "noul", "instructions": "i"}}})
                       ["answers"]) == {"one", "two"}
            for bad in ({"type": "pick", "instructions": "i"}, {"instructions": "i"}, "choice"):
                try:
                    judge.predict("s", bad)
                    raise AssertionError(f"accepted {bad!r}")
                except RequestError:
                    pass
            try:
                judge.choice("s", "i", {"only": "one"})
                raise AssertionError("the server's 400 was swallowed")
            except RequestError as error:
                assert "too few options" in str(error), error
        assert process.poll() is not None, "close() left the server running"

        broken = Path(tmp) / "broken.gguf"
        broken.write_bytes(b"")
        try:
            GgufJudge.from_pretrained(broken, server_bin=__file__, startup_timeout=30)
            raise AssertionError("a server that died on start was reported ready")
        except RuntimeError as error:
            assert "exited with code 1" in str(error) and "boom" in str(error), error
        try:
            GgufJudge.from_pretrained(tmp, server_bin=Path(tmp) / "no-such-server")
            raise AssertionError("a missing server binary was accepted")
        except FileNotFoundError:
            pass
    print("OK")


if __name__ == "__main__":
    serve(sys.argv) if "--port" in sys.argv else main()
