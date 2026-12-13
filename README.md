# FRIDA-Decisions V2 28B-A2.5B на Apple Silicon

[GGUF Q4_K_M](https://huggingface.co/amekhrishvili/FRIDA-Decisions-V2-28B-A2.5B-GGUF) работает в пропатченном
`llama-server` на Metal. Репозиторий разделён на четыре части; карта для агентов — [AGENTS.md](AGENTS.md).

| Папка | Что внутри |
|---|---|
| [server/](server/AGENTS.md) | запуск сервера (`serve.py`), сборка, [лучшая версия и параметры](server/state.md) |
| [client/](client/AGENTS.md) | класс `GgufJudge(url)`: говорит только с портом и `POST /v1/systemone` |
| [patches/](patches/AGENTS.md) | патчи llama.cpp и отчёты о них |
| [benchmarks/](benchmarks/AGENTS.md) | скрипты замеров и результаты, привязанные к патчам |
| [protocol/](protocol/AGENTS.md) | контракт `/v1/systemone`, общий для сервера и клиента |

## Запуск на Mac

Нужны Xcode Command Line Tools, `cmake`, [uv](https://docs.astral.sh/uv/) и около 20 ГБ на диске.

```bash
uv venv && source .venv/bin/activate
uv pip install -e client -r server/requirements.txt
python client/test_frida_gguf.py      # проверка клиента без модели, секунды
bash server/build_macos.sh            # llama.cpp на закреплённом коммите + патчи, сборка под Metal
python server/serve.py --port 8080    # первый запуск качает 16,8 ГБ; держит сервер до Ctrl+C
python client/sanity_check.py --url http://127.0.0.1:8080
```

Какую версию и какие параметры брать, записано в [server/state.md](server/state.md). Проверка кэша — [benchmarks/prefix-cache](benchmarks/prefix-cache/PROTOCOL.md).

## Без компилятора, git и sudo

Если Command Line Tools поставить нельзя, возьмите готовый `llama-server`: его собирает
GitHub Actions тем же `server/build_macos.sh` и кладёт в релиз. Нужен только uv.

```bash
curl -fL https://github.com/yosuke-yuikimatsu/frida-v2-gguf-mac/archive/refs/heads/main.tar.gz | tar -xz
cd frida-v2-gguf-mac-main
mkdir -p llama.cpp/build/bin
curl -fL https://github.com/yosuke-yuikimatsu/frida-v2-gguf-mac/releases/download/llama-server-0c8a9726/llama-server-macos-arm64.tar.gz | tar -xz -C llama.cpp/build/bin
uv venv && source .venv/bin/activate
uv pip install -e client -r server/requirements.txt
python client/test_frida_gguf.py
python server/serve.py --port 8080
```

Бинарник не подписан сертификатом разработчика. Если политика ноутбука запрещает такие программы,
сервер не запустится, и причина будет в логе, путь к которому печатает `serve.py`.

## Сервер

`python server/serve.py --port 8080 --ctx 16384 --slots 2` печатает адрес и держит сервер до Ctrl+C. Он слушает только `127.0.0.1`.
Все флаги описаны в [server/SERVING.md](server/SERVING.md). Из другого процесса к серверу подключается `GgufJudge("http://127.0.0.1:8080")`.

## Использование

Вопросы и ответы — pydantic-модели. Тип вопроса задаёт модель схемы, а тип ответа из неё выводится.

| Тип | Вопрос | Ответ | Метод |
|---|---|---|---|
| выбор одного варианта | `ChoiceQuestion` | `ChoiceAnswer` | `judge.choice` |
| оценка по шкале | `ScoreQuestion` | `ScoreAnswer` | `judge.score` |
| да/нет | `NoulQuestion` | `NoulAnswer` | `judge.noul` |
| ранжирование | `RankingQuestion` | `RankingAnswer` | `judge.ranking` |

```python
from frida_gguf import ChoiceQuestion, GgufJudge, NoulQuestion, Request

judge = GgufJudge("http://127.0.0.1:8080")
state = "Клиент не может войти в личный кабинет. Код из СМС не приходит."

# Общий метод: схема определяет тип вопроса и тип ответа.
question = ChoiceQuestion(instructions="Куда направить?",
                          criteria={"login": "Вход и доступ", "billing": "Оплата"})
answer = judge.predict(state, question)       # ChoiceAnswer
answer.choice, answer.probabilities, answer.confidence

# Схему можно передать и словарём: модель выбирается по полю "type".
judge.predict(state, {"type": "noul", "instructions": "Клиент не может войти?"}).noul

# Методы по типам собирают схему сами и вызывают predict.
judge.choice(state, "Куда направить?", {"login": "Вход и доступ", "billing": "Оплата"}).choice
judge.score(state, "Насколько срочно?", ["Низкая", "Средняя", "Высокая"]).score
judge.noul(state, "Клиент не может войти?").noul
judge.ranking(state, "Что релевантнее?", {"sms": "Не приходит код", "pay": "Отмена перевода"}).ranking

# Несколько вопросов за один запрос.
response = judge(Request(state=state, questions={
    "route": question, "blocked": NoulQuestion(instructions="Клиент не может войти?")}))
response.answers["route"].choice, response.usage.input_tokens
```

Полные примеры входа и выхода есть в докстрингах методов (`help(GgufJudge.choice)`), а пример данных
каждой модели — в её JSON-схеме: `ChoiceAnswer.model_json_schema()["examples"]`. Числа в примерах
условные. Ответ превращается в словарь через `answer.model_dump()`. Схема с ошибкой даёт
`pydantic.ValidationError` ещё до обращения к серверу.

Патч и веса взяты из стороннего репозитория, не от Сбера. Скрипт сборки проверяет SHA-256 патча.
