#!/usr/bin/env bash
# Build the patched llama-server for FRIDA-Decisions V2 GGUF on Apple Silicon (Metal).
# Leaves the binary at llama.cpp/build/bin/llama-server, where server/serve.py looks for it.
set -euo pipefail
cd "$(dirname "$0")/.."

LLAMA_COMMIT=0c8a9726cb38c1136401241f965f21be0368a6fb
# amekhrishvili/FRIDA-Decisions-V2-28B-A2.5B-GGUF, the same revision server/serve.py downloads.
PORT_REVISION=a1398353b2fdb74d1bcaf866c041fb5df944b0d3
PATCH_SHA256=4fdf05d532cc3741f9086e7f153f8a61338228d5c60efe21a751a72a5ae7d153
PATCH_URL="https://huggingface.co/amekhrishvili/FRIDA-Decisions-V2-28B-A2.5B-GGUF/resolve/$PORT_REVISION/frida-v2-llamacpp.patch"

if [ "$(uname -sm)" != "Darwin arm64" ]; then
    echo "This script builds for Apple Silicon macOS; this machine is $(uname -sm)." >&2
    exit 1
fi
for tool in git cmake curl shasum; do
    command -v "$tool" >/dev/null || { echo "Missing $tool (xcode-select --install; brew install cmake)." >&2; exit 1; }
done

curl -fsSL "$PATCH_URL" -o frida-v2-llamacpp.patch
# The patch is third-party code compiled into the server: build only the reviewed bytes.
echo "$PATCH_SHA256  frida-v2-llamacpp.patch" | shasum -a 256 -c -

[ -d llama.cpp/.git ] || git init -q llama.cpp
git -C llama.cpp fetch --depth 1 https://github.com/ggml-org/llama.cpp.git "$LLAMA_COMMIT"
# --force drops an earlier application of the patch, so the script can be run again.
git -C llama.cpp checkout -q --detach --force FETCH_HEAD
git -C llama.cpp apply ../frida-v2-llamacpp.patch
# The stack is server/patches.lst, in order; see server/state.md for the one to prefer.
grep -v -E '^[[:space:]]*(#|$)' server/patches.lst | while read -r patch; do
    git -C llama.cpp apply "../patches/$patch"
done

# Metal and -mcpu=native are the defaults on Apple Silicon; the chat UI is not needed.
# Static and without OpenSSL (the server only serves 127.0.0.1 over HTTP): one file
# that depends on the system alone, so a binary built on one Mac runs on another.
cmake -S llama.cpp -B llama.cpp/build -DCMAKE_BUILD_TYPE=Release -DGGML_METAL=ON -DLLAMA_USE_PREBUILT_UI=OFF \
    -DBUILD_SHARED_LIBS=OFF -DLLAMA_OPENSSL=OFF
cmake --build llama.cpp/build --config Release -j --target llama-server
llama.cpp/build/bin/llama-server --version
echo "Built: $PWD/llama.cpp/build/bin/llama-server"
