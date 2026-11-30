"""Local BGE embeddings. Persist under chunk id and source fingerprint, never user queries."""

import functools
import hashlib
import threading

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from scripts.model import FILES, REV
from store import data_dir

MODEL = "bge-small-zh-v1.5:int8:" + REV + ":cls256:v1"
_lock = threading.Lock()


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS vectors(
      chunk_id INTEGER PRIMARY KEY REFERENCES m_chunks(id) ON DELETE CASCADE,
      fingerprint TEXT NOT NULL, model TEXT NOT NULL, vector BLOB NOT NULL)""")


@functools.lru_cache(maxsize=1)
def engine(folder):
    for name, (_, expected) in FILES.items():
        path = folder / name
        if (
            not path.exists()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise FileNotFoundError("本地向量模型未安装或校验失败")
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    return tokenizer, ort.InferenceSession(
        str(folder / "model.onnx"), opts, providers=["CPUExecutionProvider"]
    )


def ready():
    try:
        engine(data_dir() / "models" / "bge")
        return True
    except (FileNotFoundError, RuntimeError):
        return False


def encode(texts):
    tok, sess = engine(data_dir() / "models" / "bge")
    with _lock:
        items = tok.encode_batch(texts)
        feed = {
            name: np.array([getattr(item, attr) for item in items], dtype=np.int64)
            for name, attr in (
                ("input_ids", "ids"),
                ("attention_mask", "attention_mask"),
                ("token_type_ids", "type_ids"),
            )
        }
        cls = sess.run(None, feed)[0][:, 0, :]
    return cls / np.maximum(np.linalg.norm(cls, axis=1, keepdims=True), 1e-9)


def save_batch(conn, rows):
    embeddings = encode([r["text"] for r in rows])
    # Deletion/replacement during inference must never resurrect a retired chunk.
    conn.executemany(
        """INSERT OR REPLACE INTO vectors(chunk_id,fingerprint,model,vector)
        SELECT id,sha256,?,? FROM m_chunks WHERE id=? AND sha256=?""",
        [
            (MODEL, v.astype("<f4").tobytes(), r["id"], r["sha256"])
            for r, v in zip(rows, embeddings)
        ],
    )
    conn.commit()


def index_pending(conn, batch=12):
    rows = conn.execute(
        """SELECT c.id,c.sha256,c.text FROM m_chunks c LEFT JOIN vectors v
        ON c.id=v.chunk_id AND v.model=? AND v.fingerprint=c.sha256 WHERE v.chunk_id IS NULL AND c.category NOT IN ('graphic','metadata')
        ORDER BY c.id LIMIT ?""",
        (MODEL, batch),
    ).fetchall()
    if rows:
        save_batch(conn, rows)
    return len(rows)


def scores(conn, question, rows, lexical_order):
    if not rows or not ready():
        return {}
    lookup = {r["id"]: r for r in rows}
    cached = {}
    ids = list(lookup)
    for off in range(0, len(ids), 500):
        group = ids[off : off + 500]
        sql = (
            "SELECT chunk_id,fingerprint,vector FROM vectors WHERE model=? AND chunk_id IN ("
            + ",".join("?" for _ in group)
            + ")"
        )
        for cid, sha, vec in conn.execute(sql, [MODEL, *group]):
            if sha == lookup[cid]["sha256"]:
                cached[cid] = np.frombuffer(vec, dtype="<f4")
    # Newly uploaded material can answer before background indexing completes.
    fresh = [rows[i] for i in lexical_order[:20] if rows[i]["id"] not in cached]
    if fresh:
        emb = encode([r["text"] for r in fresh])
        cached.update({r["id"]: v for r, v in zip(fresh, emb)})
    q = encode(["为这个句子生成表示以用于检索相关文章：" + question])[0]
    sims = np.stack(list(cached.values())) @ q
    return dict(zip(cached, map(float, sims)))
