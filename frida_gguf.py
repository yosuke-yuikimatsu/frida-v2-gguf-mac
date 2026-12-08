"""FRIDA-Decisions V2 28B-A2.5B (GGUF Q4_K_M) on Apple Silicon.

The GGUF port has no in-process API: the decision logic lives in the patched
`llama-server` (`POST /v1/systemone`). `GgufJudge` starts that server on Metal
and talks to it, with the request format of the official `OnnxJudge`.

    judge = GgufJudge.from_pretrained()        # downloads the GGUF, starts the server
    judge.choice("Код из СМС не приходит.", "Куда направить?",
                 {"login": "Вход и доступ", "billing": "Оплата"})["choice"]
    judge.predict("Курьер опоздал.", {"type": "noul", "instructions": "Это жалоба?"})["noul"]
    judge({"state": "...", "questions": {...}})["answers"]     # several questions at once
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
import time
import weakref
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_REPO_ID = "amekhrishvili/FRIDA-Decisions-V2-28B-A2.5B-GGUF"
# The revision whose patch build_macos.sh builds; the weights and the server go together.
DEFAULT_REVISION = "a1398353b2fdb74d1bcaf866c041fb5df944b0d3"
GGUF_FILE = "frida-v2-28b-Q4_K_M.gguf"
DEFAULT_SERVER = Path(__file__).resolve().parent / "llama.cpp" / "build" / "bin" / "llama-server"
TYPES = ("choice", "score", "noul", "ranking")


class RequestError(ValueError):
    """The server rejected the request (HTTP 4xx): a bad schema, or a prompt over the context."""


def _resolve_gguf(path_or_repo, revision) -> Path:
    """A .gguf file or a folder holding it as is, otherwise a Hugging Face repo id."""
    path = Path(path_or_repo)
    if path.is_file():
        return path
    if path.is_dir():
        return path / GGUF_FILE
    from huggingface_hub import hf_hub_download

    return Path(hf_hub_download(str(path_or_repo), GGUF_FILE, revision=revision))


def _stop(process):
    process.terminate()
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        process.kill()


class GgufJudge:
    """Request in, answers out, like the official judges; the model runs in llama-server."""

    backend = "llama.cpp-gguf"

    def __init__(self, url: str, timeout: float = 600):
        """Attach to a patched llama-server that is already running at `url`."""
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.process = None
        self.log_path = None

    @classmethod
    def from_pretrained(cls, path_or_repo=DEFAULT_REPO_ID, revision: str | None = DEFAULT_REVISION,
                        server_bin=None, ctx: int = 8192, slots: int = 2, server_args=(),
                        startup_timeout: float = 900, timeout: float = 600) -> "GgufJudge":
        """Download the GGUF if needed, start llama-server with every layer on Metal, wait for it.

        path_or_repo: a .gguf file, a folder with it, or a Hugging Face repo id.
        server_bin: the patched llama-server (default: $FRIDA_LLAMA_SERVER, then the
            one build_macos.sh leaves next to this file).
        ctx: tokens per candidate sequence (state + instructions + one option).
        slots: candidate sequences evaluated in parallel.
        server_args: extra llama-server flags, e.g. ["--mmproj", "...gguf"] for images.
        """
        server = Path(server_bin or os.environ.get("FRIDA_LLAMA_SERVER") or DEFAULT_SERVER)
        if not server.is_file():
            raise FileNotFoundError(f"No patched llama-server at {server}: run build_macos.sh "
                                    "or set FRIDA_LLAMA_SERVER")
        model = _resolve_gguf(path_or_repo, revision)
        if not model.is_file():
            raise FileNotFoundError(f"No GGUF at {model}")
        # shortcut: the port is free now and may be taken before the server binds it;
        # the start then fails with the reason in the log, call from_pretrained again.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        # A file, not a pipe: nobody reads a pipe here, and a full one would stall the server.
        log = tempfile.NamedTemporaryFile(prefix="frida-llama-server-", suffix=".log", delete=False)
        process = subprocess.Popen(
            [str(server), "-m", str(model), "-ngl", "all", "-c", str(ctx * slots), "-np", str(slots),
             "--host", "127.0.0.1", "--port", str(port), "--no-webui", *server_args],
            stdout=log, stderr=subprocess.STDOUT)
        log.close()
        judge = cls(f"http://127.0.0.1:{port}", timeout)
        judge.process, judge.log_path = process, log.name
        # Stops the server on close(), on garbage collection and at interpreter exit.
        judge._finalizer = weakref.finalize(judge, _stop, process)
        judge._wait_ready(startup_timeout)
        return judge

    def _wait_ready(self, startup_timeout):
        deadline = time.monotonic() + startup_timeout
        while self.process.poll() is None and time.monotonic() < deadline:
            try:
                with urlopen(self.url + "/health", timeout=5):
                    return
            except (URLError, OSError):     # not listening yet, or 503 while the weights load
                time.sleep(0.5)
        reason = ("exited with code %s" % self.process.returncode if self.process.poll() is not None
                  else "was not ready in %s s" % startup_timeout)
        self.close()
        tail = Path(self.log_path).read_text(errors="replace")[-2000:]
        raise RuntimeError(f"llama-server {reason}. Log {self.log_path} ends with:\n{tail}")

    def close(self):
        """Stop the server this judge started. A judge attached by URL has nothing to stop."""
        if self.process is not None:
            self._finalizer()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------------ requests
    def judge(self, request: dict) -> dict:
        """The official request, `{"state": ..., "questions": {id: {type, instructions, criteria}}}`.

        Returns the server response: `answers` (one per question), `usage`, `model`.
        """
        http = Request(self.url + "/v1/systemone", data=json.dumps(request, ensure_ascii=False).encode(),
                       headers={"Content-Type": "application/json"})
        try:
            with urlopen(http, timeout=self.timeout) as response:
                return json.load(response)
        except HTTPError as error:
            body = error.read().decode(errors="replace")
            try:
                message = json.loads(body)["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = body
            if 400 <= error.code < 500:
                raise RequestError(message) from error
            raise RuntimeError(f"llama-server returned HTTP {error.code}: {message}") from error

    __call__ = judge

    def predict(self, state, schema: dict) -> dict:
        """Answer one question about `state` (text or any JSON value).

        `schema` is the official question object and its "type" picks the question type:

            {"type": "choice",  "instructions": "...", "criteria": {"id": "description", ...}}
            {"type": "score",   "instructions": "...", "criteria": ["level 0", "level 1", ...]}
            {"type": "noul",    "instructions": "..."}                    # yes/no
            {"type": "ranking", "instructions": "...", "criteria": {"id": "passage", ...}}

        Returns the answer of that question. The server validates the rest of the schema.
        """
        if not isinstance(schema, dict) or schema.get("type") not in TYPES:
            raise RequestError(f'schema["type"] must be one of {TYPES}')
        return self.judge({"state": state, "questions": {"q": schema}})["answers"]["q"]

    def choice(self, state, instructions, options: dict) -> dict:
        """Pick one of `options` (`{id: description}`): `["choice"]`, `["probabilities"]`."""
        return self.predict(state, {"type": "choice", "instructions": instructions, "criteria": options})

    def score(self, state, instructions, levels: list) -> dict:
        """Place the state on the ordered `levels`: `["score"]` is the expected level, 0..N-1."""
        return self.predict(state, {"type": "score", "instructions": instructions, "criteria": levels})

    def noul(self, state, instructions, criteria: dict | None = None) -> dict:
        """Yes/no: `["noul"]` is the probability of yes. `criteria` may reword "true" / "false"."""
        return self.predict(state, {"type": "noul", "instructions": instructions, "criteria": criteria})

    def ranking(self, state, instructions, candidates) -> dict:
        """Order `candidates` (`{id: text}` or a list) best first: `["ranking"]`, `["scores"]`."""
        return self.predict(state, {"type": "ranking", "instructions": instructions, "criteria": candidates})
