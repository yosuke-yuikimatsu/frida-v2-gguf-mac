"""Start the model as a server and keep it running until Ctrl+C.

    python server/serve.py                 # a random free port
    python server/serve.py --port 8080 --ctx 16384 --slots 4
    python server/serve.py --port 8080 -t 8            # unknown flags go to llama-server

The server listens on 127.0.0.1 only and answers `POST /v1/systemone` (see
../protocol/v1-systemone.md). Clients attach by URL. This process owns the
llama-server child for its whole life; see AGENTS.md for the lifecycle rules.
"""
import argparse
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

DEFAULT_REPO_ID = "amekhrishvili/FRIDA-Decisions-V2-28B-A2.5B-GGUF"
# The revision whose patch build_macos.sh builds; the weights and the server go together.
DEFAULT_REVISION = "a1398353b2fdb74d1bcaf866c041fb5df944b0d3"
GGUF_FILE = "frida-v2-28b-Q4_K_M.gguf"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SERVER = ROOT / "llama.cpp" / "build" / "bin" / "llama-server"
STATE_DIR = Path.home() / ".cache" / "frida"


def resolve_gguf(path_or_repo, revision=DEFAULT_REVISION) -> Path:
    path = Path(path_or_repo)
    if path.is_dir():
        return path / GGUF_FILE
    if path.suffix == ".gguf":
        return path
    from huggingface_hub import hf_hub_download     # only the download path needs it
    return Path(hf_hub_download(str(path_or_repo), GGUF_FILE, revision=revision))


def _alive(pid: int) -> bool:
    if os.name == "nt":     # os.kill(pid, 0) would terminate the process on Windows
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)     # QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259    # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class Server:
    """A running llama-server. `stop` is idempotent."""

    def __init__(self, process, url, log_path, pid_file):
        self.process, self.url, self.log_path, self._pid_file = process, url, log_path, pid_file

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self._pid_file.unlink(missing_ok=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()


def start(model=DEFAULT_REPO_ID, revision=DEFAULT_REVISION, server_bin=None, port=None,
          ctx=8192, slots=2, server_args=(), startup_timeout=900, log_path=None,
          state_dir=STATE_DIR) -> Server:
    """Start llama-server on Metal and wait until it is healthy.

    Raises FileNotFoundError (no binary or GGUF), RuntimeError (a server is already
    running, or this one died or was not ready in time; the message ends with its log).
    """
    server = Path(server_bin or os.environ.get("FRIDA_LLAMA_SERVER") or DEFAULT_SERVER)
    if not server.is_file():
        raise FileNotFoundError(f"No patched llama-server at {server}: run server/build_macos.sh "
                                "or set FRIDA_LLAMA_SERVER")
    gguf = resolve_gguf(model, revision)
    if not gguf.is_file():
        raise FileNotFoundError(f"No GGUF at {gguf}")
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    pid_file = state_dir / "server.pid"
    if pid_file.exists():
        old = int(pid_file.read_text() or 0)
        if old and _alive(old):
            raise RuntimeError(f"A llama-server is already running (pid {old}, {pid_file}). "
                               "A second copy would load the weights twice; stop it first.")
        pid_file.unlink()
    if port is None:
        # shortcut: the port is free now and may be taken before the server binds it;
        # the start then fails with the reason in the log, call start again.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
    log = Path(log_path or state_dir / "server.log")
    if log.exists():
        log.replace(log.with_suffix(".log.1"))
    with open(log, "wb") as log_file:       # a file, not a pipe: a full pipe would stall the server
        process = subprocess.Popen(
            [str(server), "-m", str(gguf), "-ngl", "all", "-c", str(ctx * slots), "-np", str(slots),
             "--host", "127.0.0.1", "--port", str(port), "--no-webui", *server_args],
            stdout=log_file, stderr=subprocess.STDOUT)
    pid_file.write_text(str(process.pid))
    if os.name == "posix":
        # Outlives a SIGKILLed parent, which no handler can catch: stops the child then.
        subprocess.Popen(["sh", "-c", f"while kill -0 {os.getpid()} 2>/dev/null; do sleep 2; done; "
                                      f"kill {process.pid} 2>/dev/null"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    running = Server(process, f"http://127.0.0.1:{port}", str(log), pid_file)
    deadline = time.monotonic() + startup_timeout
    while process.poll() is None and time.monotonic() < deadline:
        try:
            with urlopen(running.url + "/health", timeout=5):
                return running
        except (URLError, OSError):     # not listening yet, or 503 while the weights load
            time.sleep(0.5)
    reason = (f"exited with code {process.returncode}" if process.poll() is not None
              else f"was not ready in {startup_timeout} s")
    running.stop()
    tail = log.read_text(errors="replace")[-2000:]
    raise RuntimeError(f"llama-server {reason}. Log {log} ends with:\n{tail}")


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

    # SIGTERM and SIGHUP end the process like Ctrl+C, so the finally block stops the child.
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: sys.exit(0))
    with start(args.model, port=args.port, ctx=args.ctx, slots=args.slots,
               server_args=server_args) as server:
        print(f"FRIDA is ready at {server.url} (server log: {server.log_path}). Ctrl+C stops it.", flush=True)
        try:
            code = server.process.wait()
        except (KeyboardInterrupt, SystemExit):
            return
    sys.exit(f"llama-server exited with code {code}; see {server.log_path}")


if __name__ == "__main__":
    main()
