"""Local-only format readers. Bboxes use normalized coordinates with top-left origin."""
import csv
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pymupdf
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

SUPPORTED = {'.pdf', '.pptx', '.docx', '.txt', '.md'}
CHINESE = re.compile(r'[\u3400-\u9fff]')
SCAN_WARNING = '扫描 OCR 转写，字词、上下标、电荷、键线与箭头需对照原页。'


def validate(path, ext):
    if ext == '.ppt':
        raise ValueError('旧版 PPT 请转存为 PPTX 或 PDF。')
    if ext not in SUPPORTED:
        raise ValueError('支持 PDF、PPTX、DOCX、Markdown 或 TXT。')
    if ext == '.pdf':
        with pymupdf.open(path) as doc:
            if not doc.is_pdf or doc.needs_pass or not 0 < len(doc) <= 2500:
                raise ValueError('请上传无需密码、含 1 至 2500 页的 PDF。')
    elif ext in {'.docx', '.pptx'}:
        with zipfile.ZipFile(path) as z:
            files = z.infolist()
            required = 'word/document.xml' if ext == '.docx' else 'ppt/presentation.xml'
            if required not in z.namelist() or len(files) > 12000 or sum(i.file_size for i in files) > 180*1024**2:
                raise ValueError('Office 文件结构或展开大小超出限制。')
            if any(i.file_size > 48*1024**2 for i in files):
                raise ValueError('Office 内部单项过大。')
    elif path.stat().st_size > 8*1024**2:
        raise ValueError('纯文本文件上限为 8 MiB。')


def clean_bbox(rect, width, height):
    return [round(max(0, min(1, v / scale)), 5) for v, scale in zip(rect, [width,height,width,height])]


def block(text, bbox=None, kind='body', heading='', confidence=None):
    return dict(text=text.strip(), bbox=bbox, kind=kind, heading=heading, conf=confidence)


def ocr_rows(docpath, cache, number, *, binary_dir=None):
    target = cache / f'{number:04d}.json'
    if target.is_file():
        return json.loads(target.read_text()), 'Vision OCR' if (cache/'vision').exists() else '本地 OCR'
    cache.mkdir(parents=True, exist_ok=True)
    if sys.platform == 'darwin' and shutil.which('swiftc'):
        binary = (binary_dir or cache.parent.parent) / 'vision_ocr_local'
        if not binary.exists():
            import tempfile
            with tempfile.TemporaryDirectory(dir=binary.parent) as build:
                staged = Path(build) / binary.name
                subprocess.run(['swiftc','-O',str(Path(__file__).parent/'scripts/vision_ocr.swift'),'-o',str(staged)], check=True, capture_output=True, timeout=120)
                staged.replace(binary)
        subprocess.run([str(binary),str(docpath),str(cache),str(number),str(number)],check=True,capture_output=True,timeout=90)
        if not target.exists():
            raise ValueError('本地 Vision 未生成此页转写。')
        (cache/'vision').touch()
        return json.loads(target.read_text()), 'Vision OCR'
    exe = shutil.which('tesseract')
    if not exe:
        raise ValueError('缺少本地中文 OCR，请安装 Tesseract 及 chi_sim、eng 后重试。')
    with pymupdf.open(docpath) as d:
        p = d[number-1]
        scale = min(2.8, 3000 / max(p.rect.width, p.rect.height))
        pix = p.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)
        res = subprocess.run([exe,'stdin','stdout','-l','chi_sim+eng','--psm','3','tsv'],input=pix.tobytes('png'),capture_output=True,timeout=120)
    if res.returncode:
        raise ValueError('Tesseract 无法处理本页，请检查 chi_sim、eng 中文和英文语言包。')
    grouped = {}
    for row in csv.DictReader(io.StringIO(res.stdout.decode('utf-8')),delimiter='\t'):
        if row['level'] != '5' or not row.get('text','').strip(): continue
        key = (row['block_num'],row['par_num'],row['line_num'])
        grouped.setdefault(key,[]).append(row)
    rows = []
    for words in grouped.values():
        x,y = min(int(w['left']) for w in words),min(int(w['top']) for w in words)
        r,b = max(int(w['left'])+int(w['width']) for w in words),max(int(w['top'])+int(w['height']) for w in words)
        rows.append(dict(text=' '.join(w['text'] for w in words), bbox=clean_bbox([x,y,r,b],pix.width,pix.height),conf=sum(float(w['conf']) for w in words)/len(words)/100))
    target.write_text(json.dumps(rows,ensure_ascii=False));return rows, 'Tesseract OCR'


def native_rows(page):
    rows=[]
    for b in page.get_text('dict',flags=pymupdf.TEXTFLAGS_TEXT)['blocks']:
        for line in b.get('lines',[]):
            s=''.join(span['text'] for span in line['spans']).strip()
            if s: rows.append(dict(text=s,bbox=clean_bbox(line['bbox'],page.rect.width,page.rect.height),conf=None))
    return rows


def pdf_page(path, pdf, number, cache, force_scan=False):
    p=pdf[number-1]
    if max(p.rect.width, p.rect.height) > 5000:
        raise ValueError('页幅超出本地渲染限制。')
    rows=native_rows(p)
    images=[clean_bbox(im['bbox'],p.rect.width,p.rect.height) for im in p.get_image_info()]
    scanned=force_scan or not any(len(r['text'])>4 for r in rows)
    if scanned:
        rows,method=ocr_rows(path,cache,number)
    else:
        method='PDF 文字层'
        if any((b[2]-b[0])*(b[3]-b[1]) > .65 for b in images): method='扫描件内附 OCR'
    return dict(method=method, rows=rows, images=images, heading='', number=number, paged=True,warning=SCAN_WARNING if 'OCR' in method else ('含原图，图中结构和机理需对照原件。' if images else ''))


def text_pages(path):
    data=path.read_bytes()
    try: text=data.decode('utf-8-sig')
    except UnicodeDecodeError:
        try: text=data.decode('gb18030')
        except UnicodeDecodeError as exc: raise ValueError('请转存为 UTF-8 中文文本。') from exc
    if '\x00' in text: raise ValueError('文本含二进制内容。')
    headings=[];para=[];parts=[]
    def flush():
        if para: parts.append(block('\n'.join(para),heading=' / '.join(t for _,t in headings)));para.clear()
    for line in text.splitlines():
        h=re.match(r'^(#{1,6})\s+(.+)',line)
        if h:
            flush();level=len(h[1]); headings[:]=[(l,t)for l,t in headings if l<level]+[(level,h[2].strip())]
        elif line.strip(): para.append(line)
        else: flush()
    flush()
    for i,b in enumerate(parts,1):
        yield dict(number=i,blocks=[b],heading=b['heading'],method='原始文本',images=[],warning='',paged=False)


def word_pages(path):
    doc=Document(path); headings=[];n=0
    for item in doc.iter_inner_content():
        if isinstance(item,Paragraph):
            s=item.text.strip();name=item.style.name or ''
            if not s: continue
            m=re.match(r'(?:Heading|标题)\s*(\d+)',name,re.I)
            if m:
                level=int(m[1]);headings[:]=[(l,t) for l,t in headings if l<level]+[(level,s)];continue
            blocks=[block(s)]
        elif isinstance(item,Table):
            blocks=[block(' | '.join(c.text.strip() for c in row.cells),kind='table') for row in item.rows]
        else: continue
        n+=1
        yield dict(number=n,blocks=blocks,heading=' / '.join(t for _,t in headings),method='DOCX 段落',images=[],warning='文档中的绘图、公式或浮动对象以原件为准。',paged=False)


def slides(path):
    deck=Presentation(path); w,h=deck.slide_width,deck.slide_height
    for n,slide in enumerate(deck.slides,1):
        title=slide.shapes.title.text.strip() if slide.shapes.title is not None else ''
        blocks=[]; images=[]
        def walk(shapes):
            for sh in shapes:
                box=clean_bbox((sh.left,sh.top,sh.left+sh.width,sh.top+sh.height),w,h)
                if sh.shape_type==MSO_SHAPE_TYPE.GROUP:
                    walk(sh.shapes)
                elif sh.shape_type==MSO_SHAPE_TYPE.PICTURE:
                    images.append(box)
                elif sh.has_text_frame:
                    blocks.extend(block(p.text,box) for p in sh.text_frame.paragraphs if p.text.strip())
                elif sh.has_table:
                    blocks.extend(block(' | '.join(c.text for c in r.cells),box,'table') for r in sh.table.rows)
        walk(slide.shapes)
        if slide.has_notes_slide:
            frame=slide.notes_slide.notes_text_frame
            if frame and frame.text.strip(): blocks.append(block(frame.text,kind='notes'))
        yield dict(number=n,blocks=blocks,heading=title,images=images,method='PPTX 幻灯片',warning='含图像，图中结构需对照幻灯片。' if images else '',paged=True)
