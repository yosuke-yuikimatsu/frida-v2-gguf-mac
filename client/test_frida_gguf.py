"""Self-check of the client without a model: `python client/test_frida_gguf.py`.

A fake server on a local port answers /v1/systemone in the shape of the real
one and echoes each question back inside its answer. The client is tested only
through its URL, as in production.
"""
import json
import math
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from pydantic import ValidationError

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


@contextmanager
def fake_server():
    http = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    try:
        yield GgufJudge(f"http://127.0.0.1:{http.server_port}")
    finally:
        http.shutdown()


def check_examples():
    """The shared protocol examples and the examples in the JSON schemas are valid."""
    shared = Path(__file__).resolve().parent.parent / "protocol" / "examples"
    for name, model in (("request", Request), ("response", Response)):
        files = sorted(shared.glob(f"{name}-*.json"))
        assert files, f"no {name} examples in {shared}"
        for file in files:
            model.model_validate_json(file.read_text(encoding="utf-8"))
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
    with fake_server() as judge:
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
    print("OK")


if __name__ == "__main__":
    main()
