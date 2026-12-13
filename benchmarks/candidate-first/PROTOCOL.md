# Проверка обратного порядка FRIDA V2 до патча C++

Проверьте на действующем `/v1/systemone`, сохраняется ли качество ранжирования и восстанавливает ли сервер состояние длинного сценария после смены короткого входа. Для обоих прогонов используйте один GGUF и бинарник из ветки `fix/frida-prefix-cache`.

## Подготовьте данные

Создайте локальный `cases.json`. В `candidates` положите девять полных сценариев под стабильными ID. В `cases` положите короткие входы из рабочей выборки. Запишите правильный ID в `expected`, если он известен. Пример показывает структуру файла.

```json
{
  "candidates": {"login": "Полный сценарий входа", "shipping": "Полный сценарий доставки"},
  "cases": [
    {"id": "a", "state": "Не приходит код", "expected": "login"},
    {"id": "b", "state": "Посылка пропала", "expected": "shipping"}
  ]
}
```

Для проверки кэша первые два входа должны различаться в начале. Скрипт использует первый сценарий из `candidates` для обоих входов.

Получите ветку и запустите сервер с одним слотом. Для другого файла весов передайте `--model /путь/к/модели.gguf`. Поднимите `--ctx`, если пара не помещается. Сохраните тот же лимит и те же параметры Metal во всех сравниваемых прогонах.

```bash
git fetch origin
git switch fix/frida-prefix-cache
git pull --ff-only
git rev-parse HEAD
bash server/build_macos.sh
shasum -a 256 llama.cpp/build/bin/llama-server
python server/serve.py --port 8080 --ctx 8192 --slots 1 --ctx-checkpoints 32 --cache-ram 0 --verbosity 4 --log-colors off
```

Путь к trace появится в строке `FRIDA is ready`. В этой конфигурации проверка опирается на состояние живого слота.

## Сравните качество

Скопируйте скрипт ниже в локальный `probe_candidate_first.py` и запустите `python probe_candidate_first.py quality > quality.json`.

Штатный вызов передаёт короткий `state` и девять сценариев. Для обратного порядка скрипт передаёт длинный сценарий в `state` и короткий текст в два кандидата с разными ID. Дубликат удовлетворяет требованию минимум двух кандидатов. Скрипт берёт один raw score и сортирует все сценарии по этим scores. В обеих схемах текущий порт удаляет `<|mark|>` при рендеринге и получает пустую секцию инструкции.

```python
import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen

data = json.loads(Path("cases.json").read_text(encoding="utf-8"))
candidates, cases = data["candidates"], data["cases"]


def post(path, body):
    request = Request(
        "http://127.0.0.1:8080" + path,
        json.dumps(body, ensure_ascii=False).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=600) as response:
        return json.load(response)


def ranking(state, options):
    answer = post("/v1/systemone", {
        "state": state,
        "questions": {
            "q": {"type": "ranking", "instructions": "<|mark|>", "criteria": options}
        },
    })["answers"]["q"]
    if answer["scores"].keys() != options.keys():
        raise ValueError(f"Unexpected score IDs: {answer['scores'].keys()}")
    return answer["scores"]


def reverse_score(scenario, state):
    return ranking(scenario, {"probe": state, "zz_duplicate": state})["probe"]


mode = sys.argv[1]
if mode == "quality":
    rows = []
    for case in cases:
        state = case["state"]
        standard = ranking(state, candidates)
        reverse = {key: reverse_score(text, state) for key, text in candidates.items()}
        rows.append({
            "id": case["id"],
            "expected": case.get("expected"),
            "standard_order": sorted(standard, key=lambda key: (-standard[key], key)),
            "reverse_order": sorted(reverse, key=lambda key: (-reverse[key], key)),
            "standard_scores": standard,
            "reverse_scores": reverse,
        })
    labeled = [row for row in rows if row["expected"] is not None]
    changed = [row["id"] for row in rows
               if row["standard_order"][0] != row["reverse_order"][0]]
    result = {
        "cases": len(rows),
        "top1_changes": changed,
        "labeled": len(labeled),
        "standard_correct": sum(row["standard_order"][0] == row["expected"] for row in labeled),
        "reverse_correct": sum(row["reverse_order"][0] == row["expected"] for row in labeled),
        "rows": rows,
    }
elif mode in {"warm", "cold"}:
    key, scenario = next(iter(candidates.items()))
    a, b = cases[:2]
    if a["state"] == b["state"]:
        raise ValueError("Cache probe needs two different states")

    def tokens(state):
        prompt = f"<|im_start|>{scenario}<|im_end|><|im_end|>{state}<|im_end|>"
        return post("/tokenize", {
            "content": prompt, "add_special": False, "parse_special": True,
        })["tokens"]

    lcp = 0
    for left, right in zip(tokens(a["state"]), tokens(b["state"])):
        if left != right:
            break
        lcp += 1
    result = {"scenario": key, "lcp": lcp, "b_id": b["id"]}
    if mode == "warm":
        result["a_score"] = reverse_score(scenario, a["state"])
    result["b_score"] = reverse_score(scenario, b["state"])
else:
    raise SystemExit("Use quality, warm, or cold")

print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
```

Сравните `standard_correct` и `reverse_correct` на размеченных входах. Просмотрите `top1_changes`, включая случаи с близкими scores и случаи, где правильный сценарий уступил после перестановки. При отсутствии разметки проверьте смены победителя вручную. Согласие между двумя порядками само по себе показывает стабильность выбора.

## Подтвердите восстановление кэша

1. Перезапустите сервер с той же командой, чтобы убрать состояние после проверки качества. Выполните `python probe_candidate_first.py warm > warm.json`. Скрипт отправит A, затем B с тем же сценарием. Сохраните путь к логу как `WARM_LOG`.
2. Остановите сервер и запустите свежий процесс с той же командой. Выполните `python probe_candidate_first.py cold > cold.json`. Скрипт отправит только B. Сохраните путь к логу как `COLD_LOG`.
3. Проверьте trace. Для прогона warm сопоставьте первые две задачи ранжирования с A, следующие две с B. Для каждой задачи берите первую строку `cached n_tokens`. Поздние строки могут учитывать токены, вычисленные той же задачей.

```bash
grep -E 'created context checkpoint|restored context checkpoint|cached n_tokens =|forcing full prompt' "$WARM_LOG"
grep -E 'cached n_tokens =|forcing full prompt' "$COLD_LOG"
```

4. У первой задачи B в warm найдите восстановленный checkpoint и положительный `cached n_tokens`. Для общего префикса около 5000 токенов ожидаемая точка около 4096 при шаге 1024. Сверьте её с `lcp` и trace. У первой задачи B в cold ожидается 0 кэшированных токенов. Если warm тоже показывает 0, сохраните лог с созданием и восстановлением checkpoint либо сообщением о полном пересчёте.
5. Сравните `b_score` из двух JSON. Возьмите абсолютную разницу 0,02 как начальный допуск из [существующего теста Metal](../prefix-cache/PROTOCOL.md). При превышении сохраните значения и trace. Для текста с управляющими маркерами сравнивайте LCP на полном промпте после экранирования как в порте. Приведённый вызов `/tokenize` предполагает обычный текст без таких маркеров.

Для решения о патче сохраните версию macOS, SHA коммита и бинарника, файл или ревизию GGUF, команду сервера, три JSON и два trace. Переходите к патчу, если качество на выборке приемлемо и trace подтверждает восстановление. Задержку одного пакетного запроса с девятью сценариями предстоит измерить после патча.
