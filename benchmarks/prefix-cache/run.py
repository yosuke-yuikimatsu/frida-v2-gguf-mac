"""Verify FRIDA prefix reuse on Metal. Protocol: PROTOCOL.md next to this file."""
import argparse
import json
import math
import platform
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "client")]
from frida_gguf import GgufJudge  # noqa: E402
from serve import DEFAULT_REPO_ID, DEFAULT_SERVER, start  # noqa: E402

QUESTION = "Which document answers the customer request at the end?"
DOCS = {"login": "Recover access to a locked account.", "shipping": "Track a parcel."}
TAIL_A = " Shipping: where is my parcel?"
TAIL_B = " Login: I cannot access my account."


def verify_lcp(judge, states, expected):
    """Tokenize the two full first-candidate prompts using the pinned FRIDA template."""
    prompts = []
    for state in states:
        prompt = f"<|im_start|>{state}<|im_end|>{QUESTION}<|im_end|>{DOCS['login']}<|im_end|>"
        body = {"content": prompt, "add_special": False, "parse_special": True}
        req = Request(judge.url + "/tokenize", json.dumps(body).encode(),
                      {"Content-Type": "application/json"})
        with urlopen(req, timeout=30) as resp:
            prompts.append(json.load(resp)["tokens"])
    lcp = next((i for i, (a, b) in enumerate(zip(*prompts)) if a != b), None)
    if lcp != expected:
        raise ValueError(f"Fixture/tokenizer mismatch: expected LCP {expected}, observed {lcp}")


def task_logs(path, num_requests):
    """Group by variant task ID: the first ID in each request belongs to its first candidate."""
    grouped = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.search(r"\| task (\d+) \| (.*)", line)
        if match:
            grouped.setdefault(int(match[1]), []).append(match[2])
    ids = sorted(i for i, lines in grouped.items() if any("cached n_tokens =" in s for s in lines))
    if len(ids) != num_requests * len(DOCS):
        raise RuntimeError(f"Expected {num_requests * len(DOCS)} ranking tasks, found {ids} in {path}")
    return ["\n".join(grouped[i]) for i in ids[::len(DOCS)]]


def run_server(model, slots, lcp, mode):
    checkpoints = 0 if mode == "disabled" else 32
    flags = ["--verbosity", "4", "--log-colors", "off", "--ctx-checkpoints", str(checkpoints)]
    prefix = " x" * (lcp - 1)  # <|im_start|> supplies the first token
    states = [prefix + TAIL_A, prefix + TAIL_B]
    with start(model, server_bin=DEFAULT_SERVER, ctx=16384, slots=slots, server_args=flags) as server:
        judge = GgufJudge(server.url)
        log = Path(server.log_path)
        print(f"slots={slots} LCP={lcp} {mode} log={log}", flush=True)
        verify_lcp(judge, states, lcp)
        results = []
        for state in (states[1:] if mode == "cold" else states):
            start = time.perf_counter()
            answer = judge.ranking(state, QUESTION, DOCS)
            results.append((time.perf_counter() - start, answer))
    logs = task_logs(log, len(results))
    return results, logs


def cached(log):
    # Subsequent lines for the same task include tokens from its own earlier decode batches.
    return int(re.search(r"cached n_tokens = (\d+)", log)[1])


def compare_answers(reference, other, atol):
    if set(reference.scores) != set(DOCS) or set(other.scores) != set(DOCS):
        raise ValueError("Missing or unexpected candidate scores")
    delta = max(abs(other.scores[k] - reference.scores[k]) for k in DOCS)
    print(f"  ranking={other.ranking} scores={other.scores} max_abs_delta={delta:.6g}")
    if (reference.ranking != other.ranking or
            not all(math.isclose(other.scores[k], reference.scores[k], rel_tol=0, abs_tol=atol)
                    for k in DOCS)):
        raise ValueError(f"Ranking or score mismatch (absolute tolerance {atol})")
    return delta


def check(model, slots, lcp, atol):
    warm, (a_log, b_log) = run_server(model, slots, lcp, "enabled")
    cold, (cold_log,) = run_server(model, slots, lcp, "cold")
    disabled, (off_a, off_b) = run_server(model, slots, lcp, "disabled")
    expected = lcp // 1024 * 1024
    created = re.search(rf"created context checkpoint .*?n_tokens = {expected}, size = ([\d.]+) MiB", a_log)
    restored = re.search(rf"restored context checkpoint .*?n_tokens = {expected}, n_past = {expected},", b_log)
    counts = [cached(log) for log in (a_log, b_log, cold_log, off_a, off_b)]
    print(f"  cached [A, warm B, cold B, disabled A, disabled B] = {counts}")
    print(f"  cold ranking={cold[0][1].ranking} scores={cold[0][1].scores}")
    delta = compare_answers(cold[0][1], warm[1][1], atol)
    compare_answers(cold[0][1], disabled[1][1], atol)
    if counts != [0, expected, 0, 0, 0] or not created or not restored:
        raise RuntimeError(f"Expected creation on A and restoration of {expected} tokens on B. See logs above.")
    return (slots, lcp, warm[0][0], warm[1][0], cold[0][0], disabled[1][0],
            counts[1], created[1], delta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_REPO_ID, help=".gguf file, folder or Hugging Face repo")
    parser.add_argument("--slots", nargs="+", type=int, choices=[1, 2], default=[1, 2])
    parser.add_argument("--lcp", nargs="+", type=int, choices=[8191, 8192], default=[8192, 8191])
    parser.add_argument("--atol", type=float, default=0.02, help="Absolute tolerance for ranking logits")
    args = parser.parse_args()
    if not math.isfinite(args.atol) or args.atol < 0:
        parser.error("--atol must be finite and nonnegative")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    print(f"commit={revision} host={platform.platform()} binary={DEFAULT_SERVER} model={args.model}")
    rows = [check(args.model, slots, lcp, args.atol) for slots in args.slots for lcp in args.lcp]
    print("slots LCP   A(s)  warm_B(s) cold_B(s) disabled_B(s) restored checkpoint(MiB) max_abs_delta")
    for row in rows:
        print("{:5} {:4} {:6.2f} {:9.2f} {:9.2f} {:13.2f} {:8} {:15} {:.6g}".format(*row))
    print("OK")


if __name__ == "__main__":
    main()
