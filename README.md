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

## Использование

```python
from frida_gguf import GgufJudge

with GgufJudge.from_pretrained() as judge:
    state = "Клиент не может войти в личный кабинет. Код из СМС не приходит."

    # Общий метод: тип вопроса берётся из schema["type"].
    judge.predict(state, {"type": "choice", "instructions": "Куда направить?",
                          "criteria": {"login": "Вход и доступ", "billing": "Оплата"}})["choice"]

    # Методы по типам вызывают predict с нужной схемой.
    judge.choice(state, "Куда направить?", {"login": "Вход и доступ", "billing": "Оплата"})
    judge.score(state, "Насколько срочно?", ["Низкая", "Средняя", "Высокая"])["score"]
    judge.noul(state, "Клиент не может войти?")["noul"]
    judge.ranking(state, "Что релевантнее?", {"sms": "Не приходит код", "pay": "Отмена перевода"})["ranking"]

    # Несколько вопросов за один запрос, как в официальном API.
    judge({"state": state, "questions": {"a": {...}, "b": {...}}})["answers"]
```

`from_pretrained` принимает `ctx` (токенов на одну последовательность «состояние + вопрос + вариант»,
по умолчанию 8192), `slots` (сколько вариантов считать параллельно, по умолчанию 2) и
`server_args` для любых флагов `llama-server`. Лог сервера лежит в `judge.log_path`.

Патч и веса взяты из стороннего репозитория, не от Сбера. Скрипт сборки проверяет SHA-256 патча.
