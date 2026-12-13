"""Check that a server answers the protocol examples: python server/conformance.py http://127.0.0.1:8080

Sends every protocol/examples/request-*.json and checks the response has an answer
of the requested type for each question. Compare two backends by running it against
both and diffing the printed scores (equal within 0.02, see protocol/v1-systemone.md).
"""
import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen

EXAMPLES = Path(__file__).resolve().parent.parent / "protocol" / "examples"


def main(url: str) -> None:
    for path in sorted(EXAMPLES.glob("request-*.json")):
        body = json.loads(path.read_text(encoding="utf-8"))
        http = Request(url.rstrip("/") + "/v1/systemone", json.dumps(body, ensure_ascii=False).encode(),
                       {"Content-Type": "application/json"})
        with urlopen(http, timeout=600) as response:
            answers = json.load(response)["answers"]
        for key, question in body["questions"].items():
            assert answers[key]["type"] == question["type"], (path.name, key, answers[key])
            print(path.name, key, json.dumps(answers[key], ensure_ascii=False))
    print("OK")


if __name__ == "__main__":
    main(sys.argv[1])
