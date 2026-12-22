"""Install only the optional local generator. Never load app state or Codex files."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import venv

FILE = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
SHA256 = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
URL = (
    "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/91cad51170dc346986eccefdc2dd33a9da36ead9/"
    + FILE
)


def valid(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == SHA256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home() / ".skilltrail")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    home = args.home.expanduser().resolve()
    env = home / "engine"
    python = str(env / "bin/python")
    target = home / "models" / FILE
    if target.exists() and not valid(target):
        raise SystemExit(
            "Existing model differs from the pinned release. No files changed."
        )
    if not args.check:
        if not Path(python).exists():
            venv.EnvBuilder(with_pip=True).create(env)
        if subprocess.run(
            [python, "-IB", "-c", "import llama_cpp"], capture_output=True
        ).returncode:
            subprocess.run(
                [
                    python,
                    "-IB",
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "llama-cpp-python==0.3.38",
                ],
                env={
                    **os.environ,
                    "CMAKE_ARGS": "-DGGML_METAL=OFF",
                    "CMAKE_BUILD_PARALLEL_LEVEL": "3",
                },
                check=True,
            )
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
                temp = Path(tmp) / FILE
                subprocess.run(
                    [
                        "curl",
                        "-q",
                        "-fLSs",
                        "--proto",
                        "=https",
                        "--retry",
                        "2",
                        "--max-time",
                        "1800",
                        URL,
                        "-o",
                        str(temp),
                    ],
                    check=True,
                )
                if not valid(temp):
                    raise SystemExit("Downloaded model failed SHA256 verification.")
                os.link(temp, target)
    if not Path(python).is_file() or not target.is_file():
        raise SystemExit("Missing Qwen engine or model.")
    subprocess.run([python, "-IB", "-c", "from llama_cpp import Llama"], check=True)
    print("Verified Qwen weight and llama-cpp-python.")


if __name__ == "__main__":
    main()
