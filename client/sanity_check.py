"""Sanity check against a running server: ask every question type, check the obvious answers.

    python server/serve.py --port 8080            # in another terminal
    python client/sanity_check.py --url http://127.0.0.1:8080
"""
import argparse
import json
import math
import time

from frida_gguf import ChoiceQuestion, GgufJudge, NoulQuestion, Request

STATE = "Клиент не может войти в личный кабинет. Код из СМС не приходит."
ROUTE = {"login": "Вход и восстановление доступа", "billing": "Оплата и возвраты"}
DOCS = {"sms": "Что делать, если не приходит код из СМС", "transfer": "Как отменить перевод"}


def timed(label, call):
    started = time.perf_counter()
    answer = call()
    print(f"{label:<14}{(time.perf_counter() - started) * 1000:8.0f} ms  "
          f"{json.dumps(answer.model_dump(), ensure_ascii=False)[:200]}")
    return answer


def is_distribution(answer, keys):
    p = answer.probabilities
    return set(p) == set(keys) and math.isclose(sum(p.values()), 1, abs_tol=1e-6)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="base URL of a running server")
    args = parser.parse_args()

    judge = GgufJudge(args.url)
    # The first call also warms the server up; read the timings from the later ones.
    timed("warm-up", lambda: judge.noul(STATE, "Это обращение клиента?"))

    route = timed("choice", lambda: judge.choice(STATE, "Куда направить обращение?", ROUTE))
    assert is_distribution(route, ROUTE) and route.choice == "login", route

    # Opposite answers on one state: a broken backend returns the same number for both.
    yes = timed("noul (yes)", lambda: judge.noul(STATE, "Клиент не может войти в личный кабинет?"))
    no = timed("noul (no)", lambda: judge.noul(STATE, "Клиент просит вернуть деньги за заказ?"))
    assert yes.noul > 0.5 > no.noul, (yes, no)

    urgency = timed("score", lambda: judge.score(STATE, "Насколько срочно помочь?",
                                                 ["Низкая", "Средняя", "Высокая"]))
    assert is_distribution(urgency, "012") and 0 <= urgency.score <= 2, urgency

    ranked = timed("ranking", lambda: judge.ranking(STATE, "Упорядочите документы по релевантности.", DOCS))
    assert ranked.ranking == ["sms", "transfer"], ranked
    assert ranked.scores["sms"] > ranked.scores["transfer"], ranked

    schema = ChoiceQuestion(instructions="Куда направить обращение?", criteria=ROUTE)
    same = timed("predict", lambda: judge.predict(STATE, schema))
    assert same.choice == route.choice, same

    both = timed("judge x2", lambda: judge(Request(state=STATE, questions={
        "route": schema, "blocked": NoulQuestion(instructions="Клиент не может войти?")})))
    assert set(both.answers) == {"route", "blocked"}, both
    assert both.usage.output_tokens == 0, both.usage

    long_state = " ".join([STATE] * 60)     # about a thousand tokens of state
    long = timed("long state", lambda: judge(Request(state=long_state, questions={"route": schema})))
    print("long state input tokens:", long.usage.input_tokens)
    print("OK")


if __name__ == "__main__":
    main()
