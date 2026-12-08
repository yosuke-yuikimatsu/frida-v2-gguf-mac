"""Sanity check on the Mac: start the model, ask every question type, check the obvious answers.

    python sanity_check.py                       # downloads the 16.8 GB GGUF on the first run
    python sanity_check.py --model /path/to.gguf
    python sanity_check.py --url http://127.0.0.1:8080    # a server that is already running
"""
import argparse
import json
import math
import time

from frida_gguf import DEFAULT_REPO_ID, GgufJudge

STATE = "Клиент не может войти в личный кабинет. Код из СМС не приходит."
ROUTE = {"login": "Вход и восстановление доступа", "billing": "Оплата и возвраты"}
DOCS = {"sms": "Что делать, если не приходит код из СМС", "transfer": "Как отменить перевод"}


def timed(label, call):
    started = time.perf_counter()
    answer = call()
    print(f"{label:<14}{(time.perf_counter() - started) * 1000:8.0f} ms  "
          f"{json.dumps(answer, ensure_ascii=False)[:200]}")
    return answer


def is_distribution(answer, keys):
    p = answer["probabilities"]
    return set(p) == set(keys) and math.isclose(sum(p.values()), 1, abs_tol=1e-6)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_REPO_ID, help=".gguf file, folder or Hugging Face repo")
    parser.add_argument("--url", help="use a running patched llama-server instead of starting one")
    args = parser.parse_args()

    started = time.perf_counter()
    judge = GgufJudge(args.url) if args.url else GgufJudge.from_pretrained(args.model)
    print(f"ready in {time.perf_counter() - started:.1f} s at {judge.url}, log: {judge.log_path}")
    with judge:
        # The first call also warms the server up; read the timings from the later ones.
        timed("warm-up", lambda: judge.noul(STATE, "Это обращение клиента?"))

        route = timed("choice", lambda: judge.choice(STATE, "Куда направить обращение?", ROUTE))
        assert is_distribution(route, ROUTE) and route["choice"] == "login", route

        # Opposite answers on one state: a broken backend returns the same number for both.
        yes = timed("noul (yes)", lambda: judge.noul(STATE, "Клиент не может войти в личный кабинет?"))
        no = timed("noul (no)", lambda: judge.noul(STATE, "Клиент просит вернуть деньги за заказ?"))
        assert yes["noul"] > 0.5 > no["noul"], (yes, no)

        urgency = timed("score", lambda: judge.score(STATE, "Насколько срочно помочь?",
                                                     ["Низкая", "Средняя", "Высокая"]))
        assert is_distribution(urgency, "012") and 0 <= urgency["score"] <= 2, urgency

        ranked = timed("ranking", lambda: judge.ranking(STATE, "Упорядочите документы по релевантности.", DOCS))
        assert ranked["ranking"] == ["sms", "transfer"], ranked
        assert ranked["scores"]["sms"] > ranked["scores"]["transfer"], ranked

        schema = {"type": "choice", "instructions": "Куда направить обращение?", "criteria": ROUTE}
        same = timed("predict", lambda: judge.predict(STATE, schema))
        assert same["choice"] == route["choice"], same

        both = timed("judge x2", lambda: judge({"state": STATE, "questions": {
            "route": schema, "blocked": {"type": "noul", "instructions": "Клиент не может войти?"}}}))
        assert set(both["answers"]) == {"route", "blocked"}, both
        assert both["usage"]["output_tokens"] == 0, both["usage"]

        long_state = " ".join([STATE] * 60)     # about a thousand tokens of state
        long = timed("long state", lambda: judge({"state": long_state, "questions": {"route": schema}}))
        print("long state input tokens:", long["usage"]["input_tokens"])
    print("OK")


if __name__ == "__main__":
    main()
