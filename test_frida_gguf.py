"""Self-check of frida_gguf without the model: `python test_frida_gguf.py`.

This file doubles as a fake llama-server: started with `--port`, it serves
/health and /v1/systemone, answers in the shape of the real server and echoes
each question back inside its answer.
"""
import json
import math
import socket
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from pydantic import ValidationError

import frida_gguf
from frida_gguf import (ChoiceAnswer, ChoiceQuestion, GgufJudge, NoulAnswer, NoulQuestion,
                        RankingAnswer, RankingQuestion, Request, RequestError, Response,
                        ScoreAnswer, ScoreQuestion)


def fake_answer(question):
    """An answer shaped like the patched server's, uniform over the options."""
    kind, criteria = question["type"], question.get("criteria")
    if kind == "noul":
        return {"type": kind, "noul": 0.5}
    keys = list(criteria) if isinstance(criteria, dict) else [str(i) for i in range(len(criteria))]
    answer = {"type": kind, "probabilities": {k: 1 / len(keys) for k in keys}, "confidence": 0.0}
    if kind == "choice":
        answer["choice"] = keys[0]
    elif kind == "score":
        answer.update(score=(len(keys) - 1) / 2, legend=dict(zip(keys, criteria)))
    else:
        answer.update(ranking=keys, scores={k: 0.0 for k in keys})
    return answer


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
        if "too long" in str(body["state"]):
            return self.reply(400, {"error": {"code": 400, "message": "the request exceeds the context size",
                                              "type": "invalid_request_error"}})
        self.reply(200, {"model": "fake",
                         "answers": {k: {**fake_answer(q), "echo": q, "state": body["state"]}
                                     for k, q in body["questions"].items()},
                         "usage": {"input_tokens": 1, "output_tokens": 0}})

    def log_message(self, *args):
        pass


def serve(argv):
    if "broken" in argv[argv.index("-m") + 1]:
        sys.exit("boom: cannot load model")
    HTTPServer(("127.0.0.1", int(argv[argv.index("--port") + 1])), Fake).serve_forever()


def check_examples():
    """The examples in the JSON schemas are valid, and the numbers in them agree."""
    for model in (ChoiceQuestion, ScoreQuestion, NoulQuestion, RankingQuestion, Request,
                  ChoiceAnswer, ScoreAnswer, NoulAnswer, RankingAnswer, Response):
        for example in model.model_json_schema()["examples"]:
            parsed = model.model_validate(example)
            p = getattr(parsed, "probabilities", None)
            if p is not None:
                assert math.isclose(sum(p.values()), 1, abs_tol=1e-3), (model.__name__, p)
                entropy = -sum(x * math.log(x) for x in p.values() if x > 0)
                assert math.isclose(parsed.confidence, 1 - entropy / math.log(len(p)), abs_tol=2e-3), model.__name__
            if isinstance(parsed, ScoreAnswer):
                assert math.isclose(parsed.score, sum(int(k) * x for k, x in p.items()), abs_tol=2e-3)


def main():
    check_examples()
    # llama-server is a binary; this fake is a script, so run it through the interpreter.
    popen = subprocess.Popen
    frida_gguf.subprocess.Popen = lambda cmd, **kw: popen([sys.executable, *cmd], **kw)

    with tempfile.TemporaryDirectory() as tmp:
        model = Path(tmp) / frida_gguf.GGUF_FILE
        model.write_bytes(b"")
        judge = GgufJudge.from_pretrained(tmp, server_bin=__file__, slots=3)     # a folder with the GGUF
        process = judge.process
        with judge:
            # Each method returns its own answer model and sends the question it documents.
            cases = [
                (judge.choice("s", "i", {"a": "A", "b": "B"}), ChoiceAnswer,
                 {"type": "choice", "instructions": "i", "criteria": {"a": "A", "b": "B"}}),
                (judge.score("s", "i", ["low", "high"]), ScoreAnswer,
                 {"type": "score", "instructions": "i", "criteria": ["low", "high"]}),
                (judge.noul("s", "i"), NoulAnswer, {"type": "noul", "instructions": "i"}),
                (judge.noul("s", "i", {"true": "T"}), NoulAnswer,
                 {"type": "noul", "instructions": "i", "criteria": {"true": "T"}}),
                (judge.ranking("s", "i", ["x", "y"]), RankingAnswer,
                 {"type": "ranking", "instructions": "i", "criteria": ["x", "y"]}),
            ]
            for answer, kind, sent in cases:
                assert type(answer) is kind, answer
                assert answer.model_extra == {"echo": sent, "state": "s"}, answer
            assert cases[0][0].choice == "a" and cases[4][0].ranking == ["0", "1"]

            # predict picks the answer model from the schema, given as a model or as a dict.
            assert type(judge.predict("s", NoulQuestion(instructions="i"))) is NoulAnswer
            as_dict = judge.predict({"k": None}, {"type": "choice", "instructions": "i",
                                                  "criteria": {"a": "A", "b": "B"}})
            assert type(as_dict) is ChoiceAnswer and as_dict.model_extra["state"] == {"k": None}, as_dict

            response = judge({"state": "s", "questions": {"one": {"type": "noul", "instructions": "i"},
                                                          "two": {"type": "score", "instructions": "i",
                                                                  "criteria": ["a", "b", "c"]}}})
            assert type(response) is Response and response.usage.output_tokens == 0, response
            assert type(response.answers["one"]) is NoulAnswer and response.answers["two"].score == 1.0

            for bad in ({"type": "pick", "instructions": "i"},                           # unknown type
                        {"instructions": "i"},                                           # no type
                        {"type": "choice", "instructions": "i", "criteria": {"only": "one"}},
                        {"type": "noul", "instructions": ""},
                        {"type": "noul", "instructions": "i", "criteria": {"yes": "x"}},
                        {"type": "noul", "instructions": "i", "critera": {"true": "x"}},  # misspelt field
                        "choice"):
                try:
                    judge.predict("s", bad)
                    raise AssertionError(f"accepted {bad!r}")
                except ValidationError:
                    pass
            try:
                judge.noul("too long", "i")
                raise AssertionError("the server's 400 was swallowed")
            except RequestError as error:
                assert "exceeds the context size" in str(error), error
        assert process.poll() is not None, "close() left the server running"

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with GgufJudge.from_pretrained(tmp, server_bin=__file__, port=port) as fixed:     # a given port
            assert fixed.url == f"http://127.0.0.1:{port}", fixed.url
            assert fixed.noul("s", "i").noul == 0.5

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
