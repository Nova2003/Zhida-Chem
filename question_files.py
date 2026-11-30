"""Private question attachments. Extracts text locally without indexing the files."""

import io
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

import pymupdf
from PIL import Image, ImageOps, UnidentifiedImageError
from docx.opc.exceptions import PackageNotFoundError

import materials_parse

MAX_BYTES = 10 * 1024 * 1024
MAX_FILES = 3
MAX_TEXT = 12000
IMAGES = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
    ".tif": "TIFF",
    ".tiff": "TIFF",
}
DOCUMENTS = {".pdf", ".docx", ".pptx", ".txt", ".md"}
MAX_PAGES = 30
MAX_SCANS = 6


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS question_files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uid INTEGER NOT NULL REFERENCES users(id),
        name TEXT NOT NULL,
        content BLOB NOT NULL,
        extracted TEXT NOT NULL,
        ocr INTEGER NOT NULL,
        warning TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS question_files_owner ON question_files(uid,id);
    CREATE TABLE IF NOT EXISTS question_message_files (
        message_id INTEGER REFERENCES messages(id) ON DELETE CASCADE,
        file_id INTEGER REFERENCES question_files(id),
        position INTEGER NOT NULL,
        PRIMARY KEY(message_id,file_id)
    );
    INSERT OR IGNORE INTO schema_history(v) VALUES (2);
    """)


def extract(name, content, data_dir):
    ext = Path(name).suffix.lower()
    if ext not in IMAGES and ext not in DOCUMENTS:
        raise ValueError(
            "支持 PDF、Word（.docx）、PPTX、TXT、Markdown、PNG、JPG、WebP 和 TIFF。旧版 .doc 请另存为 .docx。"
        )
    if not content or len(content) > MAX_BYTES:
        raise ValueError("请上传不超过 10 MiB 的非空题目附件。")
    try:
        # A separate temporary directory prevents cache/path collisions between users.
        with tempfile.TemporaryDirectory(prefix="question-", dir=data_dir) as tmp:
            scratch = Path(tmp)
            source = scratch / ("attachment" + ext)
            source.write_bytes(content)
            if ext in IMAGES:
                with Image.open(io.BytesIO(content)) as image:
                    if (
                        image.format != IMAGES[ext]
                        or image.width * image.height > 24_000_000
                    ):
                        raise ValueError(
                            "文件格式与扩展名不符，或图像超过 2400 万像素。"
                        )
                    if getattr(image, "n_frames", 1) != 1:
                        raise ValueError("请上传单张静态图片。")
                    raster = ImageOps.exif_transpose(image).convert("RGB")
                    raster.thumbnail((3200, 3200))
                    source = scratch / "image.pdf"
                    raster.save(source, "PDF", resolution=170)
                return extract_pdf(
                    source, scratch / "ocr-id", data_dir, force_scan=True
                )
            materials_parse.validate(source, ext)
            if ext == ".pdf":
                return extract_pdf(source, scratch / "ocr-id", data_dir)
            readers = {
                ".docx": materials_parse.word_pages,
                ".pptx": materials_parse.slides,
                ".md": materials_parse.text_pages,
                ".txt": materials_parse.text_pages,
            }
            text: list[str] = []
            warning = ""
            last_heading = None
            for item in readers[ext](source):
                if item["warning"]:
                    warning = item["warning"]
                block = "\n".join(b["text"] for b in item["blocks"])
                if block:
                    if item["heading"] and (
                        not text or item["heading"] != last_heading
                    ):
                        text.append(item["heading"])
                    text.append(block)
                    last_heading = item["heading"]
                if sum(map(len, text)) > MAX_TEXT:
                    raise ValueError("附件文字过多。请只上传与问题有关的页面或段落。")
            return validate_text("\n\n".join(text), False, warning)
    except (
        pymupdf.FileDataError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        zipfile.BadZipFile,
        PackageNotFoundError,
    ):
        raise ValueError("无法读取该附件。请检查文件是否损坏或与扩展名相符。") from None
    except subprocess.SubprocessError:
        raise ValueError(
            "本地文字识别未完成。可换一张清晰图片，或粘贴题干后提问。"
        ) from None


def extract_pdf(source, cache, image_worker_dir, force_scan=False):
    portions = []
    scans = 0
    contains_graphics = False
    with pymupdf.open(source) as doc:
        if doc.needs_pass or not 1 <= len(doc) <= MAX_PAGES:
            raise ValueError(
                "题目 PDF 需未加密，最多 30 页。较长文档请截取题目所在页。"
            )
        for i, page in enumerate(doc, 1):
            if max(page.rect.width, page.rect.height) > 5000:
                raise ValueError("附件中有页面尺寸过大。")
            native = [r["text"] for r in materials_parse.native_rows(page)]
            images = page.get_image_info()
            vector_graphics = bool(page.get_drawings()) if not native else False
            contains_graphics |= bool(images) or vector_graphics
            scanned = force_scan or not any(s.strip() for s in native)
            if scanned and (images or vector_graphics or force_scan):
                if scans >= MAX_SCANS:
                    raise ValueError("一份附件最多识别 6 个扫描页。请截取题目页。")
                rows, _ = materials_parse.ocr_rows(
                    source, cache, i, binary_dir=image_worker_dir
                )
                native = [r["text"] for r in rows if r["text"].strip()]
                scans += 1
            if native:
                label = "" if force_scan else f"第 {i} 页\n"
                portions.append(label + "\n".join(native))
            if sum(map(len, portions)) > MAX_TEXT:
                raise ValueError("附件文字过多。请只上传与问题有关的页面。")
    warning = ""
    if scans:
        warning = "已用本机 OCR 提取文字。请核对下标、电荷、键线和箭头，可把确认后的内容写入问题。"
    elif contains_graphics:
        warning = "已提取 PDF 文字。结构图、曲线及图中的公式需对照原件。"
    return validate_text("\n\n".join(portions), bool(scans), warning)


def validate_text(text, ocr, warning):
    text = text.strip().replace("\x00", "")
    if not text:
        raise ValueError("附件中未识别到可用文字。请补充文字题干或换用清晰的文件。")
    if len(text) > MAX_TEXT:
        raise ValueError("附件文字过多。请只上传与问题有关的页面。")
    return text, ocr, warning


def save(db, uid, upload, data_dir):
    name = Path((upload.filename or "").replace("\\", "/")).name.strip()
    if not name or len(name) > 180 or re.search(r"[\x00-\x1f\x7f]", name):
        raise ValueError("附件名称无效。")
    content = upload.file.read(MAX_BYTES + 1)
    extracted, ocr, warning = extract(name, content, data_dir)
    fid = db.execute(
        "INSERT INTO question_files(uid,name,content,extracted,ocr,warning) VALUES(?,?,?,?,?,?)",
        (uid, name, content, extracted, ocr, warning),
    ).lastrowid
    return view(fid, name, extracted, ocr, warning)


def view(fid, name, extracted, ocr, warning):
    return {
        "id": fid,
        "name": name,
        "ocr": bool(ocr),
        "warning": warning,
        "preview": extracted[:1600],
        "preview_more": len(extracted) > 1600,
    }


def get_all(db, uid, ids):
    result = []
    for fid in ids:
        row = db.execute(
            "SELECT id,name,extracted,ocr,warning FROM question_files WHERE id=? AND uid=?",
            (fid, uid),
        ).fetchone()
        if row is None:
            raise FileNotFoundError("附件不存在或无权访问")
        result.append(dict(row))
    return result


def history(db, uid, message_id):
    return [
        view(*r)
        for r in db.execute(
            """
        SELECT f.id,f.name,f.extracted,f.ocr,f.warning FROM question_files f
        JOIN question_message_files q ON q.file_id=f.id
        WHERE q.message_id=? AND f.uid=? ORDER BY q.position""",
            (message_id, uid),
        )
    ]


def original(db, uid, fid):
    row = db.execute(
        "SELECT name,content FROM question_files WHERE id=? AND uid=?", (fid, uid)
    ).fetchone()
    if row is None:
        raise FileNotFoundError("附件不存在或无权访问")
    return row["name"], row["content"]


def discard(db, uid, fid):
    get_all(db, uid, [fid])
    if db.execute(
        "SELECT 1 FROM question_message_files WHERE file_id=?", (fid,)
    ).fetchone():
        raise ValueError("附件已用于历史对话。")
    if not db.execute(
        "DELETE FROM question_files WHERE id=? AND uid=?", (fid, uid)
    ).rowcount:
        raise FileNotFoundError("附件不存在或无权访问")
