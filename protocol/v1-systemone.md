# Contract: POST /v1/systemone (version 1)

Source of truth for the request and response shapes is the pydantic models in `client/frida_gguf.py` (`Request`, `Response`); the JSON in `examples/` is generated from them.

- **Request:** `{"state": <text|object|array>, "questions": {<id>: <question>}}`. A question has `type` (`choice`, `score`, `noul`, `ranking`), `instructions` and, except for `noul`, `criteria` (object or array of at least two options).
- **Response:** `{"model", "answers": {<id>: <answer>}, "usage": {"input_tokens", "output_tokens"}}`. Each answer has the same `type` and the raw `probabilities` or `scores` the type needs.
- **Errors:** HTTP 4xx with `{"error": {"code", "message", "type"}}` (for example a sequence over the context size).
- **Equivalence rule:** two backends are equivalent if the same request gives the same ranking and scores within 0.02.

Server health: `GET /health` returns 200 when ready.
