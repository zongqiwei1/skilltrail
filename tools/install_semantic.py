"""Opt-in install of MiniLM assets. No application imports or workspace reads."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import venv


MODEL = "https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/resolve/e8f8c211226b894fcb81acc59f3b34ba3efd5f42/"
FILES = {
    "model.onnx": (
        "onnx/model_qint8_arm64.onnx",
        "783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672",
    ),
    "tokenizer.json": (
        "tokenizer.json",
        "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8",
    ),
}


def valid(path, expected):
    if not path.is_file():
        return False
    h = hashlib.sha256()
    with path.open("rb") as reader:
        for chunk in iter(lambda: reader.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest() == expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home() / ".skilltrail")
    parser.add_argument(
        "--check", action="store_true", help="Verify an existing installation offline"
    )
    args = parser.parse_args()
    os.umask(0o077)
    home = args.home.expanduser().resolve()
    env = home / "semantic"
    python = str(env / "bin/python")
    folder = home / "models/minilm"
    if not args.check:
        venv.EnvBuilder(with_pip=True).create(env)
        subprocess.run(
            [
                python,
                "-IB",
                "-m",
                "pip",
                "install",
                "--only-binary=:all:",
                "--disable-pip-version-check",
                "onnxruntime==1.20.1",
                "numpy==1.26.4",
                "tokenizers==0.21.4",
            ],
            check=True,
        )
        folder.mkdir(parents=True, exist_ok=True)
    for filename, (url, expected) in FILES.items():
        target = folder / filename
        if valid(target, expected):
            continue
        if target.exists() or args.check:
            raise SystemExit("Missing or mismatched model file: " + filename)
        with tempfile.TemporaryDirectory(dir=folder) as td:
            temp = Path(td) / filename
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
                    "900",
                    MODEL + url,
                    "-o",
                    str(temp),
                ],
                check=True,
            )
            if not valid(temp, expected):
                raise SystemExit("Download failed verification: " + filename)
            os.replace(temp, target)
    subprocess.run(
        [python, "-IB", "-c", "import numpy, onnxruntime, tokenizers"], check=True
    )
    print("MiniLM files and runtime verified.")


if __name__ == "__main__":
    main()
