import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import materials
import store
import vectors

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="增量建立本地 BGE 向量索引")
    parser.add_argument("--all", action="store_true", help="处理全部待索引片段")
    args = parser.parse_args()
    with store.database() as db:
        materials.init(db)
        vectors.init(db)
        if not vectors.ready():
            parser.exit(2, "请先运行 python scripts/model.py 安装并验证模型。\n")
        total = 0
        while n := vectors.index_pending(db):
            total += n
            if total % 120 == 0:
                print("已编码", total, flush=True)
            if not args.all:
                break
        print("本次新增向量", total)
