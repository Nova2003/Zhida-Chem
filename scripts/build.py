"""Produce the same static assets served by the production ASGI app."""

import ast
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    static = ROOT / "static"
    dist = ROOT / "dist" / "web"
    dist.mkdir(parents=True, exist_ok=True)
    node = shutil.which("node")
    hashes = {}
    for src in sorted(static.rglob("*")):
        if not src.is_file():
            continue
        data = src.read_bytes()
        if re.search(rb"sk-[A-Za-z0-9_-]{20,}", data):
            raise SystemExit("前端包含疑似密钥")
        if src.suffix == ".js":
            if node:
                subprocess.run(
                    [node, "--input-type=module", "--check"], input=data, check=True
                )
            for dep in re.findall(r"""\bfrom\s*['"](\.[^'"]+)['"]""", data.decode()):
                if not (src.parent / dep).is_file():
                    raise SystemExit("缺少前端资源 " + dep)
        rel = src.relative_to(static)
        dst = dist / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        hashes[rel.as_posix()] = hashlib.sha256(data).hexdigest()
    if "index.html" not in hashes:
        raise SystemExit("缺少入口")
    for py in [*ROOT.glob("*.py"), *(ROOT / "scripts").glob("*.py")]:
        ast.parse(py.read_text(), filename=str(py))
    (dist.parent / "manifest.json").write_text(json.dumps(hashes, indent=2) + "\n")
    print(f"构建完成，{len(hashes)} 个本地前端文件，服务端语法通过。")


if __name__ == "__main__":
    main()
