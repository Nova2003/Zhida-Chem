"""Fetch pinned, public model artifacts. No user materials or keys are sent."""

import argparse
import hashlib
import os
from pathlib import Path
import tempfile
import urllib.request

REV = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
FILES = {
    "model.onnx": (
        "onnx/model_quantized.onnx",
        "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
    ),
    "tokenizer.json": (
        "tokenizer.json",
        "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
    ),
}


def main():
    parser = argparse.ArgumentParser(description="安装固定版本本地中文向量模型")
    parser.add_argument(
        "--mirror", action="store_true", help="使用 hf-mirror.com，同一 SHA-256 校验"
    )
    args = parser.parse_args()
    host = "hf-mirror.com" if args.mirror else "huggingface.co"
    path = (
        Path(os.getenv("ZHIDA_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
        / "models"
        / "bge"
    )
    path.mkdir(parents=True, exist_ok=True)
    for name, (remote, digest) in FILES.items():
        target = path / name
        if (
            target.is_file()
            and hashlib.sha256(target.read_bytes()).hexdigest() == digest
        ):
            print(name, "已验证")
            continue
        with tempfile.NamedTemporaryFile(dir=path, delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            with urllib.request.urlopen(
                f"https://{host}/Xenova/bge-small-zh-v1.5/resolve/{REV}/{remote}",
                timeout=90,
            ) as resp:
                with tmp_path.open("wb") as out:
                    while block := resp.read(1024 * 1024):
                        out.write(block)
            if hashlib.sha256(tmp_path.read_bytes()).hexdigest() != digest:
                raise ValueError("模型校验失败")
            tmp_path.replace(target)
        finally:
            tmp_path.unlink(missing_ok=True)
        print(name, "安装完成")


if __name__ == "__main__":
    main()
