# FRIDA-Decisions V2 28B-A2.5B на Apple Silicon

Класс `GgufJudge` запускает [GGUF Q4_K_M](https://huggingface.co/amekhrishvili/FRIDA-Decisions-V2-28B-A2.5B-GGUF)
через пропатченный `llama-server` на Metal. Формат запросов тот же, что у `OnnxJudge`
из [официального репозитория](https://github.com/ai-forever/FRIDA).

## Запуск на Mac

Нужны Xcode Command Line Tools, `cmake`, [uv](https://docs.astral.sh/uv/) и около 20 ГБ на диске.

```bash
uv venv && source .venv/bin/activate
uv pip install -e .
python test_frida_gguf.py      # проверка класса без модели, секунды
bash build_macos.sh            # llama.cpp на закреплённом коммите + патч, сборка под Metal
python sanity_check.py         # первый запуск качает 16,8 ГБ; четыре типа вопросов и тайминги
```

Для проверки кэша при изменении конца длинного `state` соберите сервер из исходников и пройдите [тест prefix caching на Metal](docs/prefix-cache-metal.md). Он сравнивает холодный и повторный запросы и проверяет восстановленное число токенов по логу.

## Без компилятора, git и sudo

Если Command Line Tools поставить нельзя, возьмите готовый `llama-server`: его собирает
GitHub Actions тем же `build_macos.sh` и кладёт в релиз. Нужен только uv.

```bash
curl -fL https://github.com/yosuke-yuikimatsu/frida-v2-gguf-mac/archive/refs/heads/main.tar.gz | tar -xz
cd frida-v2-gguf-mac-main
mkdir -p llama.cpp/build/bin
curl -fL https://github.com/yosuke-yuikimatsu/frida-v2-gguf-mac/releases/download/llama-server-0c8a9726/llama-server-macos-arm64.tar.gz | tar -xz -C llama.cpp/build/bin
uv venv && source .venv/bin/activate
uv pip install -e .
python test_frida_gguf.py
python sanity_check.py
```

Бинарник не подписан сертификатом разработчика. Если политика ноутбука запрещает такие программы,
сервер не запустится, и причина будет в логе, путь к которому печатает ошибка.

## Поднять модель как сервер

После сборки этой ветки обычный `serve.py` запускает Frida с prefix caching. Для общего префикса в 8192 токена задайте контекст с запасом под изменившийся хвост, вопрос и кандидата:

```bash
python serve.py --port 8080 --ctx 16384 --slots 2
```

Флаг для включения кэша не нужен. Отправляйте последовательные запросы на `POST http://127.0.0.1:8080/v1/systemone`, пока процесс работает. По умолчанию используется бинарник из `llama.cpp/build/bin`. Если у вас задана переменная `FRIDA_LLAMA_SERVER`, проверьте, что она указывает на сборку с патчем. Тест кэша запускается отдельно командой `python test_prefix_cache_metal.py` и сам управляет тестовыми процессами.

Скрипт печатает адрес и держит сервер до Ctrl+C. Сервер слушает только `127.0.0.1`.
`--ctx` — лимит токенов на одну последовательность «состояние + вопрос + вариант», `--slots` — сколько
последовательностей считать параллельно (`-np` у `llama-server`). Остальные флаги уходят в `llama-server`
как есть, например `-t 8` для числа потоков CPU.
Из другого процесса к нему подключается `GgufJudge("http://127.0.0.1:8080")`.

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

with GgufJudge.from_pretrained() as judge:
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

`from_pretrained` принимает `ctx` (токенов на одну последовательность «состояние + вопрос + вариант»,
по умолчанию 8192), `slots` (сколько вариантов считать параллельно, по умолчанию 2) и
`server_args` для любых флагов `llama-server`. Лог сервера лежит в `judge.log_path`.

Патч и веса взяты из стороннего репозитория, не от Сбера. Скрипт сборки проверяет SHA-256 патча.
