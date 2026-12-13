"""Client for FRIDA-Decisions V2 28B-A2.5B behind `POST /v1/systemone`.

`GgufJudge(url)` talks to a server that is already running; it never starts one
(see ../server/AGENTS.md). Questions and answers are pydantic models:

    ========== ================== ================ ==========================
    type       question model     answer model     method
    ========== ================== ================ ==========================
    choice     `ChoiceQuestion`   `ChoiceAnswer`   `GgufJudge.choice`
    score      `ScoreQuestion`    `ScoreAnswer`    `GgufJudge.score`
    noul       `NoulQuestion`     `NoulAnswer`     `GgufJudge.noul`
    ranking    `RankingQuestion`  `RankingAnswer`  `GgufJudge.ranking`
    ========== ================== ================ ==========================

`GgufJudge.predict` takes any question model (or its dict form) and returns the
matching answer model; `GgufJudge.judge` asks several questions in one `Request`.

    from frida_gguf import ChoiceQuestion, GgufJudge

    judge = GgufJudge("http://127.0.0.1:8080")
    answer = judge.predict(
        "Код из СМС не приходит.",
        ChoiceQuestion(instructions="Куда направить?",
                       criteria={"login": "Вход и доступ", "billing": "Оплата"}))
    print(answer.choice, answer.probabilities)

The numbers in the examples of this module are illustrative: they show the shape
of the data and are consistent with each other, but were not copied from a run.
Every model carries its example in its JSON schema (`Model.model_json_schema()`).
"""
from __future__ import annotations

import json
from typing import Annotated, Any, Literal, Union, overload
from urllib.error import HTTPError, URLError
from urllib.request import Request as HttpRequest
from urllib.request import urlopen

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

Payload = Union[str, dict[str, Any], list[Any]]
"""What the model can read: text, or a JSON object / array.

The server renders an object or an array as compact JSON with sorted keys, so
the same value always becomes the same text.
"""


# ---------------------------------------------------------------------- questions
class _Input(BaseModel):
    # A misspelt field would otherwise be dropped in silence and change the question.
    model_config = ConfigDict(extra="forbid")


class ChoiceQuestion(_Input):
    """Pick exactly one of several described options.

    Attributes:
        type: Always `"choice"`. It selects this model when a question is given as a dict.
        instructions: The question that the options answer.
        criteria: Option id -> description, at least two options. The model reads an
            option as `"<id>: <description>"`: keep ids short and neutral and put
            the meaning in the description.

    Example:
        >>> ChoiceQuestion(
        ...     instructions="Куда направить обращение?",
        ...     criteria={"login": "Вход и восстановление доступа",
        ...               "billing": "Оплата и возвраты"})
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{
        "type": "choice",
        "instructions": "Куда направить обращение?",
        "criteria": {"login": "Вход и восстановление доступа", "billing": "Оплата и возвраты"},
    }]})

    type: Literal["choice"] = "choice"
    instructions: Payload = Field(min_length=1)
    criteria: dict[str, Payload] = Field(min_length=2)


class ScoreQuestion(_Input):
    """Place the state on an ordered scale.

    Attributes:
        type: Always `"score"`.
        instructions: What is being measured.
        criteria: Descriptions of the levels, lowest first, 2 to 255 of them. Level
            `i` is `criteria[i]`; the answer names the levels `"0"` .. `"N-1"`.

    Example:
        >>> ScoreQuestion(
        ...     instructions="Насколько срочно помочь?",
        ...     criteria=["Низкая: можно ответить на неделе",
        ...               "Средняя: работа затруднена",
        ...               "Высокая: работа остановлена"])
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{
        "type": "score",
        "instructions": "Насколько срочно помочь?",
        "criteria": ["Низкая: можно ответить на неделе", "Средняя: работа затруднена",
                     "Высокая: работа остановлена"],
    }]})

    type: Literal["score"] = "score"
    instructions: Payload = Field(min_length=1)
    criteria: list[Payload] = Field(min_length=2, max_length=255)


class NoulQuestion(_Input):
    """A yes/no question, answered with the probability of "yes".

    Attributes:
        type: Always `"noul"`.
        instructions: The yes/no question.
        criteria: Optional wording of the two sides, `{"true": ..., "false": ...}`;
            either key may be left out. The defaults are "The answer to the question
            is yes." and "The answer to the question is no.".

    Example:
        >>> NoulQuestion(instructions="Клиент не может войти в личный кабинет?")
        >>> NoulQuestion(
        ...     instructions="Это жалоба?",
        ...     criteria={"true": "Автор недоволен и чего-то требует",
        ...               "false": "Автор спрашивает или благодарит"})
    """

    model_config = ConfigDict(json_schema_extra={"examples": [
        {"type": "noul", "instructions": "Клиент не может войти в личный кабинет?"},
        {"type": "noul", "instructions": "Это жалоба?",
         "criteria": {"true": "Автор недоволен и чего-то требует",
                      "false": "Автор спрашивает или благодарит"}},
    ]})

    type: Literal["noul"] = "noul"
    instructions: Payload = Field(min_length=1)
    criteria: dict[Literal["true", "false"], Payload] | None = None


class RankingQuestion(_Input):
    """Order candidate texts (passages, documents, agent actions) best first.

    Unlike a choice option, a ranking candidate is content, not a labelled option:
    its id is never shown to the model, only its text.

    Attributes:
        type: Always `"ranking"`.
        instructions: The criterion to order the candidates by.
        criteria: Candidate id -> text, at least two candidates. A plain list is
            accepted too; the ids are then `"0"`, `"1"`, ...

    Example:
        >>> RankingQuestion(
        ...     instructions="Упорядочите документы по релевантности.",
        ...     criteria={"sms": "Что делать, если не приходит код из СМС",
        ...               "transfer": "Как отменить перевод"})
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{
        "type": "ranking",
        "instructions": "Упорядочите документы по релевантности.",
        "criteria": {"sms": "Что делать, если не приходит код из СМС",
                     "transfer": "Как отменить перевод"},
    }]})

    type: Literal["ranking"] = "ranking"
    instructions: Payload = Field(min_length=1)
    criteria: Union[dict[str, Payload], list[Payload]] = Field(min_length=2)


Question = Annotated[Union[ChoiceQuestion, ScoreQuestion, NoulQuestion, RankingQuestion],
                     Field(discriminator="type")]
"""Any question. A dict is parsed into the model that its `"type"` names."""


class Request(_Input):
    """One state and the named questions to ask about it, as `GgufJudge.judge` takes it.

    Attributes:
        state: The text (or JSON value) being judged.
        questions: Question id -> question. The ids come back as the keys of
            `Response.answers`; the model never sees them.
        images: Optional images the questions are about, each a base64 string or a
            `data:image/...;base64,...` URI, at most eight. The server must have
            been started with `server_args=["--mmproj", <projector.gguf>]`.

    Example:
        >>> Request(
        ...     state="Клиент не может войти в личный кабинет. Код из СМС не приходит.",
        ...     questions={
        ...         "route": ChoiceQuestion(
        ...             instructions="Куда направить обращение?",
        ...             criteria={"login": "Вход и восстановление доступа",
        ...                       "billing": "Оплата и возвраты"}),
        ...         "blocked": NoulQuestion(instructions="Клиент не может войти?")})
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{
        "state": "Клиент не может войти в личный кабинет. Код из СМС не приходит.",
        "questions": {
            "route": {"type": "choice", "instructions": "Куда направить обращение?",
                      "criteria": {"login": "Вход и восстановление доступа",
                                   "billing": "Оплата и возвраты"}},
            "blocked": {"type": "noul", "instructions": "Клиент не может войти?"},
        },
    }]})

    state: Payload
    questions: dict[str, Question] = Field(min_length=1)
    images: list[str] | None = None


# ------------------------------------------------------------------------ answers
class _Output(BaseModel):
    # Keeps a field that a newer server adds instead of dropping it.
    model_config = ConfigDict(extra="allow")


class ChoiceAnswer(_Output):
    """The answer to a `ChoiceQuestion`.

    Attributes:
        type: Always `"choice"`.
        choice: The id of the selected option.
        probabilities: Option id -> probability; they sum to 1.
        confidence: One minus the normalised entropy of `probabilities`:
            1 when one option takes everything, 0 when all are equal.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{
        "type": "choice", "choice": "login",
        "probabilities": {"billing": 0.018, "login": 0.982}, "confidence": 0.87,
    }]})

    type: Literal["choice"]
    choice: str
    probabilities: dict[str, float]
    confidence: float


class ScoreAnswer(_Output):
    """The answer to a `ScoreQuestion`.

    Attributes:
        type: Always `"score"`.
        score: The expected level under `probabilities`, from 0 to N-1.
        probabilities: Level (`"0"` .. `"N-1"`) -> probability; they sum to 1.
        confidence: One minus the normalised entropy of `probabilities`.
        legend: Level -> the description it was given in the question.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{
        "type": "score", "score": 1.7401,
        "probabilities": {"0": 0.0256, "1": 0.2087, "2": 0.7657}, "confidence": 0.431,
        "legend": {"0": "Низкая: можно ответить на неделе", "1": "Средняя: работа затруднена",
                   "2": "Высокая: работа остановлена"},
    }]})

    type: Literal["score"]
    score: float
    probabilities: dict[str, float]
    confidence: float
    legend: dict[str, str]


class NoulAnswer(_Output):
    """The answer to a `NoulQuestion`.

    Attributes:
        type: Always `"noul"`.
        noul: The probability of "yes", from 0 to 1.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{"type": "noul", "noul": 0.9526}]})

    type: Literal["noul"]
    noul: float


class RankingAnswer(_Output):
    """The answer to a `RankingQuestion`.

    Attributes:
        type: Always `"ranking"`.
        ranking: Candidate ids, best first.
        scores: Candidate id -> raw score. Each score is computed without the other
            candidates, so use these for a top-k cut or a threshold.
        probabilities: Candidate id -> share of one unit among these candidates. It
            is not the probability that a candidate is relevant: several may be.
        confidence: One minus the normalised entropy of `probabilities`.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{
        "type": "ranking", "ranking": ["sms", "transfer"],
        "scores": {"sms": 6.41, "transfer": -1.87},
        "probabilities": {"sms": 0.9997, "transfer": 0.0003}, "confidence": 0.9966,
    }]})

    type: Literal["ranking"]
    ranking: list[str]
    scores: dict[str, float]
    probabilities: dict[str, float]
    confidence: float


Answer = Annotated[Union[ChoiceAnswer, ScoreAnswer, NoulAnswer, RankingAnswer],
                   Field(discriminator="type")]
"""Any answer; its `type` says which model it is."""


class Usage(_Output):
    """Token counts of one request.

    Attributes:
        input_tokens: Tokens the model read, summed over every candidate sequence.
        output_tokens: Always 0: the model scores candidates and generates nothing.
    """

    input_tokens: int
    output_tokens: int


class Response(_Output):
    """What `GgufJudge.judge` returns.

    Attributes:
        model: The model name the server reports.
        answers: Question id -> answer, with the ids of `Request.questions`.
        usage: Token counts of the request.
    """

    model_config = ConfigDict(json_schema_extra={"examples": [{
        "model": "frida-v2-28b-Q4_K_M.gguf",
        "answers": {
            "route": {"type": "choice", "choice": "login",
                      "probabilities": {"billing": 0.018, "login": 0.982}, "confidence": 0.87},
            "blocked": {"type": "noul", "noul": 0.9526},
        },
        "usage": {"input_tokens": 148, "output_tokens": 0},
    }]})

    model: str
    answers: dict[str, Answer]
    usage: Usage


_QUESTION: TypeAdapter[Any] = TypeAdapter(Question)


class RequestError(ValueError):
    """The server rejected the request (HTTP 4xx).

    Typical causes: a candidate sequence longer than `ctx`, or images sent to a
    server started without `--mmproj`. A question that breaks the schema fails
    earlier, with `pydantic.ValidationError` (also a `ValueError`).
    """


# ------------------------------------------------------------------------- judge
class GgufJudge:
    """FRIDA-Decisions V2 behind a typed API. It talks to a server that is already running.

    The client knows one thing: the base URL of a server that answers
    `POST /v1/systemone` (../protocol/v1-systemone.md). Starting, stopping and
    choosing the server is not its job.

    Attributes:
        url: Base URL of the server, e.g. `http://127.0.0.1:53211`.
        timeout: Seconds to wait for the answer to one request.

    Example:
        >>> judge = GgufJudge("http://127.0.0.1:8080")
        >>> judge.noul("Курьер опоздал на два часа.", "Это жалоба?").noul
        0.9526
    """

    backend = "llama.cpp-gguf"

    def __init__(self, url: str, timeout: float = 600) -> None:
        """Args:
            url: Base URL of the server, e.g. `"http://127.0.0.1:8080"`.
            timeout: Seconds to wait for the answer to one request.
        """
        self.url = url.rstrip("/")
        self.timeout = timeout

    # ------------------------------------------------------------------ requests
    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        http = HttpRequest(self.url + "/v1/systemone", data=json.dumps(body, ensure_ascii=False).encode(),
                           headers={"Content-Type": "application/json"})
        try:
            with urlopen(http, timeout=self.timeout) as response:
                result: dict[str, Any] = json.load(response)
                return result
        except HTTPError as error:
            text = error.read().decode(errors="replace")
            try:
                message = json.loads(text)["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = text
            if 400 <= error.code < 500:
                raise RequestError(message) from error
            raise RuntimeError(f"llama-server returned HTTP {error.code}: {message}") from error

    def judge(self, request: Request | dict[str, Any]) -> Response:
        """Ask several questions about one state in a single request.

        Args:
            request: A `Request`, or the same thing as a dict.

        Returns:
            A `Response`: one answer per question under the question's id, plus usage.

        Raises:
            pydantic.ValidationError: The request does not match the schema.
            RequestError: The server rejected the request, e.g. a sequence over `ctx`.
            RuntimeError: The server failed (HTTP 5xx).

        Example:
            Input:

            >>> request = Request(
            ...     state="Клиент не может войти в личный кабинет. Код из СМС не приходит.",
            ...     questions={
            ...         "route": ChoiceQuestion(
            ...             instructions="Куда направить обращение?",
            ...             criteria={"login": "Вход и восстановление доступа",
            ...                       "billing": "Оплата и возвраты"}),
            ...         "blocked": NoulQuestion(instructions="Клиент не может войти?")})
            >>> response = judge.judge(request)       # the same as judge(request)

            Output:

            >>> response.answers["route"].choice
            'login'
            >>> response.answers["blocked"].noul
            0.9526
            >>> response.model_dump()
            {'model': 'frida-v2-28b-Q4_K_M.gguf',
             'answers': {'route': {'type': 'choice', 'choice': 'login',
                                   'probabilities': {'billing': 0.018, 'login': 0.982},
                                   'confidence': 0.87},
                         'blocked': {'type': 'noul', 'noul': 0.9526}},
             'usage': {'input_tokens': 148, 'output_tokens': 0}}
        """
        body = Request.model_validate(request).model_dump(mode="json", exclude_none=True)
        return Response.model_validate(self._post(body))

    __call__ = judge

    @overload
    def predict(self, state: Payload, schema: ChoiceQuestion) -> ChoiceAnswer: ...
    @overload
    def predict(self, state: Payload, schema: ScoreQuestion) -> ScoreAnswer: ...
    @overload
    def predict(self, state: Payload, schema: NoulQuestion) -> NoulAnswer: ...
    @overload
    def predict(self, state: Payload, schema: RankingQuestion) -> RankingAnswer: ...
    @overload
    def predict(self, state: Payload, schema: dict[str, Any]
                ) -> ChoiceAnswer | ScoreAnswer | NoulAnswer | RankingAnswer: ...

    def predict(self, state: Payload, schema: Any) -> Any:
        """Answer one question about `state`; the schema decides the question type.

        Args:
            state: The text (or JSON object / array) being judged.
            schema: A question model: `ChoiceQuestion`, `ScoreQuestion`, `NoulQuestion`
                or `RankingQuestion`. A dict works too and is parsed into the model
                named by its `"type"`.

        Returns:
            The answer model of the question's type: `ChoiceAnswer` for a
            `ChoiceQuestion`, and so on. Type checkers see the exact pair.

        Raises:
            pydantic.ValidationError: The schema is not a valid question.
            RequestError: The server rejected the request, e.g. a sequence over `ctx`.
            RuntimeError: The server failed (HTTP 5xx).

        Example:
            Input, as a model:

            >>> question = ChoiceQuestion(
            ...     instructions="Куда направить обращение?",
            ...     criteria={"login": "Вход и восстановление доступа",
            ...               "billing": "Оплата и возвраты"})
            >>> answer = judge.predict("Код из СМС не приходит.", question)

            Output, a `ChoiceAnswer`:

            >>> answer.choice
            'login'
            >>> answer.model_dump()
            {'type': 'choice', 'choice': 'login',
             'probabilities': {'billing': 0.018, 'login': 0.982}, 'confidence': 0.87}

            The same input as a dict; `"type"` picks the model:

            >>> judge.predict("Код из СМС не приходит.",
            ...               {"type": "noul", "instructions": "Клиент не может войти?"})
            NoulAnswer(type='noul', noul=0.9526)
        """
        question = _QUESTION.validate_python(schema)
        return self.judge(Request(state=state, questions={"q": question})).answers["q"]

    def choice(self, state: Payload, instructions: Payload,
               options: dict[str, Payload]) -> ChoiceAnswer:
        """Pick one of several described options.

        Args:
            state: The text (or JSON object / array) being judged.
            instructions: The question that the options answer.
            options: Option id -> description, at least two.

        Returns:
            A `ChoiceAnswer`: the selected id and the probability of every option.

        Example:
            Input:

            >>> answer = judge.choice(
            ...     "Клиент не может войти в личный кабинет. Код из СМС не приходит.",
            ...     "Куда направить обращение?",
            ...     {"login": "Вход и восстановление доступа", "billing": "Оплата и возвраты"})

            Output:

            >>> answer.choice
            'login'
            >>> answer.model_dump()
            {'type': 'choice', 'choice': 'login',
             'probabilities': {'billing': 0.018, 'login': 0.982}, 'confidence': 0.87}
        """
        return self.predict(state, ChoiceQuestion(instructions=instructions, criteria=options))

    def score(self, state: Payload, instructions: Payload, levels: list[Payload]) -> ScoreAnswer:
        """Place the state on an ordered scale.

        Args:
            state: The text (or JSON object / array) being judged.
            instructions: What is being measured.
            levels: Descriptions of the levels, lowest first, 2 to 255 of them.

        Returns:
            A `ScoreAnswer`: the expected level (0 .. N-1) and the probability of every level.

        Example:
            Input:

            >>> answer = judge.score(
            ...     "Сервер заказов не отвечает сорок минут, клиенты не могут купить.",
            ...     "Насколько срочно помочь?",
            ...     ["Низкая: можно ответить на неделе", "Средняя: работа затруднена",
            ...      "Высокая: работа остановлена"])

            Output:

            >>> answer.score
            1.7401
            >>> answer.model_dump()
            {'type': 'score', 'score': 1.7401,
             'probabilities': {'0': 0.0256, '1': 0.2087, '2': 0.7657}, 'confidence': 0.431,
             'legend': {'0': 'Низкая: можно ответить на неделе',
                        '1': 'Средняя: работа затруднена',
                        '2': 'Высокая: работа остановлена'}}
        """
        return self.predict(state, ScoreQuestion(instructions=instructions, criteria=levels))

    def noul(self, state: Payload, instructions: Payload,
             criteria: dict[Literal["true", "false"], Payload] | None = None) -> NoulAnswer:
        """Answer a yes/no question with the probability of "yes".

        Args:
            state: The text (or JSON object / array) being judged.
            instructions: The yes/no question.
            criteria: Optional wording of the two sides, `{"true": ..., "false": ...}`.

        Returns:
            A `NoulAnswer`; `noul` is the probability of "yes".

        Example:
            Input:

            >>> answer = judge.noul(
            ...     "Клиент не может войти в личный кабинет. Код из СМС не приходит.",
            ...     "Клиент не может войти в личный кабинет?")

            Output:

            >>> answer.noul
            0.9526
            >>> answer.model_dump()
            {'type': 'noul', 'noul': 0.9526}
        """
        return self.predict(state, NoulQuestion(instructions=instructions, criteria=criteria))

    def ranking(self, state: Payload, instructions: Payload,
                candidates: dict[str, Payload] | list[Payload]) -> RankingAnswer:
        """Order candidate texts best first.

        Args:
            state: The text (or JSON object / array) the candidates are judged against,
                e.g. the user's query.
            instructions: The criterion to order the candidates by.
            candidates: Candidate id -> text, at least two; or a list, whose ids are
                then `"0"`, `"1"`, ... The model reads the text only, never the id.

        Returns:
            A `RankingAnswer`: the ids best first, the raw score and the share of every candidate.

        Example:
            Input:

            >>> answer = judge.ranking(
            ...     "Клиент не может войти в личный кабинет. Код из СМС не приходит.",
            ...     "Упорядочите документы по релевантности.",
            ...     {"sms": "Что делать, если не приходит код из СМС",
            ...      "transfer": "Как отменить перевод"})

            Output:

            >>> answer.ranking
            ['sms', 'transfer']
            >>> answer.model_dump()
            {'type': 'ranking', 'ranking': ['sms', 'transfer'],
             'scores': {'sms': 6.41, 'transfer': -1.87},
             'probabilities': {'sms': 0.9997, 'transfer': 0.0003}, 'confidence': 0.9966}
        """
        return self.predict(state, RankingQuestion(instructions=instructions, criteria=candidates))
