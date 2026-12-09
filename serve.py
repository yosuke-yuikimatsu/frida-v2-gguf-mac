"""Start the model and keep it running until Ctrl+C.

    python serve.py                 # a random free port
    python serve.py --port 8080 --ctx 16384 --slots 4
    python serve.py --port 8080 -t 8            # unknown flags go to llama-server

The server listens on 127.0.0.1 only. Attach to it from another process with
`GgufJudge("http://127.0.0.1:<port>")`, or post requests to `/v1/systemone`.
"""
import argparse
import sys

from frida_gguf import DEFAULT_REPO_ID, GgufJudge


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, help="port on 127.0.0.1 (default: a random free one)")
    parser.add_argument("--model", default=DEFAULT_REPO_ID, help=".gguf file, folder or Hugging Face repo")
    parser.add_argument("--ctx", type=int, default=8192,
                        help="token limit of one sequence: state + instructions + one option (default: 8192)")
    parser.add_argument("--slots", type=int, default=2,
                        help="sequences evaluated in parallel, llama-server's -np (default: 2)")
    # Anything else (-t 8, --mmproj proj.gguf, ...) is a llama-server flag.
    args, server_args = parser.parse_known_args()

    with GgufJudge.from_pretrained(args.model, port=args.port, ctx=args.ctx, slots=args.slots,
                                   server_args=server_args) as judge:
        assert judge.process is not None
        print(f"FRIDA is ready at {judge.url} (server log: {judge.log_path}). Ctrl+C stops it.", flush=True)
        try:
            code = judge.process.wait()
        except KeyboardInterrupt:
            return
    sys.exit(f"llama-server exited with code {code}; see {judge.log_path}")


if __name__ == "__main__":
    main()
