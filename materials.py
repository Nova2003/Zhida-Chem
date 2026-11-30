"""Durable private documents, recoverable local parsing and scope-filtered evidence."""
import argparse
import concurrent.futures
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import uuid
from pathlib import Path

import materials_parse as parse
from materials_layout import (BOOKS,CATALOG,NODES,UPPER_SHA,LOWER_SHA,chapter_for,
                              chapter_path, classify, printed_number,section_at,windows)
from store import connect

POOL=concurrent.futures.ThreadPoolExecutor(max_workers=2,thread_name_prefix='material')
PENDING=set()
LOCK=threading.Lock()
LIMIT_BYTES=32*1024*1024


def init(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS m_docs(
      id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER, name TEXT NOT NULL, kind TEXT NOT NULL,
      version INTEGER NOT NULL DEFAULT 1, chapters TEXT NOT NULL DEFAULT '[]', suggested TEXT NOT NULL DEFAULT '[]',
      status TEXT NOT NULL DEFAULT 'queued', detail TEXT NOT NULL DEFAULT '', total INTEGER NOT NULL DEFAULT 0,
      done INTEGER NOT NULL DEFAULT 0, chunk_count INTEGER NOT NULL DEFAULT 0, sha TEXT NOT NULL,
      ext TEXT NOT NULL, original TEXT NOT NULL, blob TEXT NOT NULL, course TEXT DEFAULT '有机化学',
      author TEXT NOT NULL DEFAULT '', created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE UNIQUE INDEX IF NOT EXISTS m_doc_hash ON m_docs(IFNULL(owner,-1),sha) WHERE status<>'deleted';
    CREATE TABLE IF NOT EXISTS m_pages(
      doc_id INTEGER REFERENCES m_docs(id), version INTEGER, n INTEGER, printed INTEGER, method TEXT,
      quality TEXT, status TEXT, heading TEXT, raw TEXT, layout TEXT, ending TEXT,
      PRIMARY KEY(doc_id,version,n));
    CREATE TABLE IF NOT EXISTS m_chunks(
      id INTEGER PRIMARY KEY AUTOINCREMENT,doc_id INTEGER NOT NULL REFERENCES m_docs(id),version INTEGER NOT NULL,
      page INTEGER NOT NULL,chapter TEXT NOT NULL,parent TEXT NOT NULL,location TEXT NOT NULL,
      quality TEXT NOT NULL,method TEXT NOT NULL,category TEXT NOT NULL,bbox TEXT,
      lo INTEGER NOT NULL,hi INTEGER NOT NULL,text TEXT NOT NULL,sha256 TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS m_chunk_filter ON m_chunks(doc_id,version,chapter);
    CREATE INDEX IF NOT EXISTS m_chunks_page ON m_chunks(doc_id,version,page);
    """)
    conn.commit()


def dbpath(conn):
    p=conn.execute('PRAGMA database_list').fetchone()[2]
    if not p:raise ValueError('导入需要持久化的本地数据库。')
    return Path(p).resolve()


def list_chapters(conn):return [{key:r[key] for key in ('id','title','parent_id')} for r in CATALOG]


def validate_chapters(items):
    if not isinstance(items,(list,tuple)) or len(items)>len(NODES) or any(str(x) not in NODES for x in items):
        raise ValueError('请选择已有教材章节。')
    return list(dict.fromkeys(str(x) for x in items))


def clean_name(name):
    if not isinstance(name,str) or not name.strip() or len(name)>220 or re.search(r'[\x00-\x1f/\\]',name):
        raise ValueError('请输入 1 至 220 字的文件名，不含目录或控制字符。')
    return name.strip()


def docrow(conn,uid,did,write=False):
    test='owner=?' if write else '(owner IS NULL OR owner=?)'
    row=conn.execute(f"SELECT * FROM m_docs WHERE id=? AND {test} AND status<>'deleted'",(did,uid)).fetchone()
    if not row:raise FileNotFoundError('资料不存在或无权访问。')
    return row


def public(r):
    statuses={'queued':'排队中','processing':'处理中','ready':'已完成','partial':'部分失败','failed':'失败'}
    return dict(id=r['id'],name=r['name'],kind=r['kind'],version=r['version'],chapters=json.loads(r['chapters']),
                suggested_chapters=json.loads(r['suggested']),status=r['status'],status_label=statuses.get(r['status'],''),
                progress=round(100*r['done']/r['total']) if r['total'] else 0,detail=r['detail'],
                pages=r['total'],chunks=r['chunk_count'],readonly=r['owner'] is None,author=r['author'],
                course=r['course'],original_name=r['original'])


def list_docs(conn,uid):
    return [public(r) for r in conn.execute("SELECT * FROM m_docs WHERE (owner=? OR owner IS NULL) AND status<>'deleted' ORDER BY owner IS NULL DESC,id",(uid,))]


def get(conn,uid,doc_id):return public(docrow(conn,uid,doc_id))


def available(conn,uid,doc_id,version,chunk_id=None,location=None):
    if chunk_id is not None and location is not None:
        match=conn.execute('SELECT 1 FROM m_chunks WHERE id=? AND doc_id=? AND version=? AND location=?',
                           (chunk_id,doc_id,version,location)).fetchone()
        if not match:return False
    return bool(conn.execute("SELECT 1 FROM m_docs WHERE id=? AND version=? AND (owner=? OR owner IS NULL) AND status<>'deleted'",(doc_id,version,uid)).fetchone())


def file(conn,uid,doc_id):
    row=docrow(conn,uid,doc_id);path=dbpath(conn).parent/row['blob']
    if not path.is_file():raise FileNotFoundError('原文件缺失，请从备份恢复。')
    return path,row['original']


def prepare(conn,uid,path,name,kind,chapters,doc_id,as_book=False):
    path=Path(path);name=clean_name(name);ext=Path(name).suffix.lower()
    chapters=validate_chapters(chapters)
    if not as_book and (uid is None or kind not in {'teacher','personal'}):raise ValueError('请选择教师资料或个人笔记。')
    if not path.is_file() or not 0<path.stat().st_size<=(180*1024**2 if as_book else LIMIT_BYTES):
        raise ValueError('文件为空或超出上传大小限制。')
    try:parse.validate(path,ext)
    except ValueError:raise
    except Exception as exc:raise ValueError('文件损坏或与扩展名不符。') from exc
    with path.open('rb') as source:sha=hashlib.file_digest(source,'sha256').hexdigest()
    if as_book and sha not in BOOKS:raise ValueError('教材与已核对的版本指纹不同，请作为个人资料导入并归类。')
    conn.commit();conn.execute('BEGIN IMMEDIATE')
    try:
        old=docrow(conn,uid,doc_id,True) if doc_id is not None else None
        same=conn.execute("SELECT * FROM m_docs WHERE owner IS ? AND sha=? AND status<>'deleted'",(uid,sha)).fetchone()
        if same:
            if old and same['id']!=old['id']:raise ValueError('同一内容已存为另一份资料。')
            conn.commit();return same
        dest=Path('files')/uuid.uuid4().hex[:2]/(uuid.uuid4().hex+ext)
        out=dbpath(conn).parent/dest;out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,out);out.chmod(0o600)
        if as_book:
            title='基础有机化学（第4版）'+BOOKS[sha][0];author='邢其毅、裴伟伟、徐瑞秋、裴坚'
        else:title=name;author='上传者 #'+str(uid)
        if old:
            did=old['id'];drop_content(conn,did)
            conn.execute("""UPDATE m_docs SET version=version+1,sha=?,ext=?,original=?,blob=?,
                         suggested='[]',status='queued',detail='',done=0,total=0,chunk_count=0 WHERE id=?""",(sha,ext,name,str(dest),did))
        else:
            did=conn.execute("INSERT INTO m_docs(owner,name,kind,chapters,sha,ext,original,blob,author) VALUES(?,?,?,?,?,?,?,?,?)",(uid,title,kind,json.dumps(chapters),sha,ext,name,str(dest),author)).lastrowid
        conn.commit()
        if old:
            (dbpath(conn).parent/old['blob']).unlink(missing_ok=True)
            clear_cache(dbpath(conn).parent,did,old['version'])
        return docrow(conn,uid,did)
    except Exception:
        conn.rollback()
        if 'out' in locals() and not conn.execute('SELECT 1 FROM m_docs WHERE blob=?',(str(dest),)).fetchone():out.unlink(missing_ok=True)
        raise


def upload(conn,uid,path,name,kind,chapters,doc_id=None):
    row=prepare(conn,uid,path,name,kind,chapters,doc_id)
    if row['status'] in ('queued','processing'):enqueue(conn,row['id'],row['version'])
    return public(row)


def drop_content(conn,did):
    conn.execute('DELETE FROM m_chunks WHERE doc_id=?',(did,))
    conn.execute('DELETE FROM m_pages WHERE doc_id=?',(did,))


def update(conn,uid,doc_id,name=None,chapters=None):
    row=docrow(conn,uid,doc_id,True)
    title=clean_name(name) if name is not None else row['name']
    ch=json.dumps(validate_chapters(chapters)) if chapters is not None else row['chapters']
    conn.execute('UPDATE m_docs SET name=?,chapters=? WHERE id=? AND owner=?',(title,ch,doc_id,uid));conn.commit()
    return get(conn,uid,doc_id)


def delete(conn,uid,doc_id):
    conn.commit();conn.execute('BEGIN IMMEDIATE')
    try:
        row=docrow(conn,uid,doc_id,True);drop_content(conn,doc_id)
        conn.execute("UPDATE m_docs SET status='deleted',detail='',chunk_count=0 WHERE id=? AND owner=?",(doc_id,uid));conn.commit()
    except Exception:conn.rollback();raise
    (dbpath(conn).parent/row['blob']).unlink(missing_ok=True)
    clear_cache(dbpath(conn).parent,doc_id,row['version'])
    return {'ok':True}


def retry(conn,uid,doc_id):
    r=docrow(conn,uid,doc_id,True)
    if r['status'] in ('partial','failed'):
        conn.execute("DELETE FROM m_pages WHERE doc_id=? AND version=? AND status='failed'",(doc_id,r['version']))
        conn.execute("UPDATE m_docs SET status='queued' WHERE id=?",(doc_id,));conn.commit()
    if r['status']!='ready':enqueue(conn,r['id'],r['version'])
    return get(conn,uid,doc_id)


def candidates(conn,uid,allowed):
    """The SQL scope set precedes every ranking stage. Parent-only material is ambiguous when any child is excluded."""
    permitted=set(allowed)&NODES.keys()
    valid={v for v in permitted if '.' in v or all(r['id'] in permitted for r in CATALOG if r['parent_id']==v)}
    if not valid:return
    query="""WITH allowed AS (SELECT value AS key FROM json_each(?))
    SELECT c.*,d.name,d.kind,d.chapters,d.sha AS document_sha FROM m_docs d JOIN m_chunks c
      ON c.doc_id=d.id AND c.version=d.version
    WHERE (d.owner IS NULL OR d.owner=?) AND d.status NOT IN ('deleted','failed')
      AND c.category NOT IN ('graphic','metadata')
      AND ((d.kind='textbook' AND c.chapter IN (SELECT key FROM allowed))
       OR (d.kind<>'textbook' AND json_array_length(d.chapters)>0 AND NOT EXISTS(
          SELECT 1 FROM json_each(d.chapters) WHERE value NOT IN (SELECT key FROM allowed))))"""
    for r in conn.execute(query,(json.dumps(sorted(valid)),uid)):
        ch=[r['chapter']] if r['kind']=='textbook' else json.loads(r['chapters'])
        yield dict(id=r['id'],doc_id=r['doc_id'],version=r['version'],kind=r['kind'],name=r['name'],chapters=ch,
                   chapter_id=ch[0],location=r['location'],quality=r['quality'],text=r['text'],sha256=r['sha256'],document_sha=r['document_sha'],
                   page=r['page'],method=r['method'],parent_id=r['parent'],bbox=json.loads(r['bbox']),start=r['lo'],end=r['hi'])


def suggestion(name,text):
    target=name+' '+text[:7000];hits=[]
    for key,node in NODES.items():
        title=node['title']
        if len(title)>1 and title in target:hits.append((key,len(title)+(8 if title in name else 0)))
    return [key for key,_ in sorted(hits,key=lambda r:-r[1])[:4]]


def write_page(conn,r,p,section):
    n=p['number'];book=r['kind']=='textbook';chapter=chapter_for(r['sha'],n) if book else ''
    if 'rows' in p:
        blocks,section=classify(p['rows'],chapter,section,book)
        printed=printed_number(r['sha'],n,p['rows'])
    else:blocks=p['blocks'];printed=None
    meta=[];texts=[];records=[];offset=0
    for idx,b in enumerate(blocks):
        t=b['text'].strip()
        if not t:continue
        c=section_at(r['sha'],n,b.get('bbox')) if book else b.get('chapter',chapter);heading=b.get('heading') or p['heading']
        if p['method']=='PPTX 幻灯片':
            loc=f'第 {n} 张幻灯片'+(' · '+heading if heading else '')+(' · 演讲者备注' if b['kind']=='notes' else '')
        elif p['paged']:
            loc=(f'书内第 {printed} 页' if printed is not None else '书内页码未确认')+f' · PDF 第 {n} 页'
            if c:loc+=' · '+chapter_path(c)
        else:loc=(heading+' · ' if heading else '')+f'段落 {n}'
        quality=p['warning']
        if b.get('conf') is not None and b['conf']<.42:quality+=' 本段识别置信度较低。'
        cat=b['kind']
        if cat=='caption':quality+=' 图表题注；图形细节仅保存在原页中。'
        if cat=='graphic':quality+=' 图形文字碎片，不能据此读取结构。'
        if book and not c:cat='metadata'
        meta.append(dict(bbox=b.get('bbox'),lo=offset,hi=offset+len(t),category=cat,conf=b.get('conf'),chapter=c))
        texts.append(t)
        if len(t)>=3:
            for a,z in windows(t):
                part=t[a:z]
                records.append((r['id'],r['version'],n,c,f"{r['id']}.{r['version']}.{n}.{idx}",loc,quality,p['method'],cat,json.dumps(b.get('bbox')),offset+a,offset+z,part,hashlib.sha256(part.encode()).hexdigest()))
        offset+=len(t)+1
    raw='\n'.join(texts)
    state='review' if p['warning'] or not raw else 'ok'
    warning=p['warning'] or ('本页无可确认文字，请查看原件。' if not raw else '')
    layout=dict(blocks=meta,images=p['images'])
    # Validate provenance before publishing any evidence.
    if any(raw[v[10]:v[11]]!=v[12] for v in records):raise ValueError('摘录范围校验失败。')
    conn.execute('INSERT INTO m_pages VALUES(?,?,?,?,?,?,?,?,?,?,?)',(r['id'],r['version'],n,printed,p['method'],warning,state,p['heading'],raw,json.dumps(layout,ensure_ascii=False),section))
    conn.executemany('INSERT INTO m_chunks(doc_id,version,page,chapter,parent,location,quality,method,category,bbox,lo,hi,text,sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',records)
    return section,len(records)


def private_cache(root,docid,v):
    return root/'private-ocr'/str(docid)/str(v)


def clear_cache(root,docid,v):
    path=private_cache(root,docid,v)
    if path.is_dir():shutil.rmtree(path)


def work(path,did,v):
    conn=sqlite3.connect(path,timeout=60);conn.row_factory=sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    lockdir=path.parent/'material-locks';lockdir.mkdir(exist_ok=True)
    try:
        with open(lockdir/f'{did}-{v}.lock','a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return
            r=conn.execute("SELECT * FROM m_docs WHERE id=? AND version=? AND status IN ('queued','processing')",(did,v)).fetchone()
            if not r:return
            filepath=path.parent/r['blob']; ext=r['ext'];pdf=None
            cache=(path.parent/'ocr-cache'/r['sha'] if r['kind']=='textbook' else private_cache(path.parent,did,v))
            try:
                if ext=='.pdf':
                    pdf=parse.pymupdf.open(filepath);total=len(pdf)
                    fn=lambda n:parse.pdf_page(filepath,pdf,n,cache,r['kind']=='textbook')
                else:
                    gen={'.pptx':parse.slides,'.docx':parse.word_pages,'.md':parse.text_pages,'.txt':parse.text_pages}[ext]
                    pages=list(gen(filepath));total=len(pages);fn=lambda n:pages[n-1]
                if total==0:raise ValueError('没有可处理的文字段落或幻灯片。')
                conn.execute("UPDATE m_docs SET status='processing',total=?,detail='本地解析和索引中' WHERE id=? AND version=? AND status<>'deleted'",(total,did,v));conn.commit()
                processed={row['n']:row['ending'] for row in conn.execute('SELECT n,ending FROM m_pages WHERE doc_id=? AND version=?',(did,v))}
                section='';done=len(processed)
                for n in range(1,total+1):
                    if n in processed:section=processed[n] or '';continue
                    try:
                        payload=fn(n);error=None
                    except Exception as exc:
                        payload=None;error=safe_error(exc)
                    conn.execute('BEGIN IMMEDIATE')
                    current=conn.execute("SELECT 1 FROM m_docs WHERE id=? AND version=? AND status='processing'",(did,v)).fetchone()
                    if not current:conn.rollback();return
                    if error:
                        conn.execute("INSERT INTO m_pages VALUES(?,?,?,NULL,'',?,'failed','','','{}','')",(did,v,n,error));count=0;section=''
                    else:section,count=write_page(conn,r,payload,section)
                    done+=1
                    conn.execute('UPDATE m_docs SET done=?,chunk_count=chunk_count+? WHERE id=?',(done,count,did));conn.commit()
                fails=conn.execute("SELECT COUNT(*) FROM m_pages WHERE doc_id=? AND version=? AND status='failed'",(did,v)).fetchone()[0]
                first=conn.execute("SELECT quality FROM m_pages WHERE doc_id=? AND version=? AND status='failed' ORDER BY n LIMIT 1",(did,v)).fetchone()
                status='ready' if not fails else ('failed' if fails==total else 'partial')
                det=f'{total} 页或段落已处理'+(f'，{fails} 处失败；{first[0]}' if fails else '，可核对原件。')
                preview=conn.execute('SELECT raw FROM m_pages WHERE doc_id=? AND version=? ORDER BY n LIMIT 8',(did,v))
                suggested=[] if r['kind']=='textbook' else suggestion(r['name'],'\n'.join(x[0] for x in preview))
                conn.execute("UPDATE m_docs SET status=?,detail=?,suggested=? WHERE id=? AND version=? AND status='processing'",(status,det,json.dumps(suggested),did,v));conn.commit()
            except Exception as exc:
                conn.rollback()
                conn.execute("UPDATE m_docs SET status='failed',detail=? WHERE id=? AND version=? AND status<>'deleted'",(safe_error(exc),did,v));conn.commit()
            finally:
                if pdf is not None:pdf.close()
                active=conn.execute("SELECT 1 FROM m_docs WHERE id=? AND version=? AND status<>'deleted'",(did,v)).fetchone()
                if not active and r['kind']!='textbook':clear_cache(path.parent,did,v)
    finally:conn.close()


def safe_error(exc):
    if isinstance(exc,ValueError):return str(exc)[:230]
    if isinstance(exc,FileNotFoundError):return '解析所需的文件或本地程序缺失。'
    return '本地解析失败（'+type(exc).__name__+'），请查看原文件并重试。'


def enqueue(conn,did,v):
    key=(dbpath(conn),did,v)
    with LOCK:
        if key in PENDING:return
        PENDING.add(key)
    def run():
        try:work(*key)
        finally:
            with LOCK:PENDING.discard(key)
    POOL.submit(run)


def recover(conn):
    for did,v in conn.execute("SELECT id,version FROM m_docs WHERE status IN ('processing','queued')"):
        enqueue(conn,did,v)


def import_book(conn,path,vol):
    f=Path(path)
    with f.open('rb') as fp:sha=hashlib.file_digest(fp,'sha256').hexdigest()
    expected=UPPER_SHA if vol=='upper' else LOWER_SHA
    if sha!=expected:raise ValueError('所选册次与经核对的原件指纹不一致。')
    row=prepare(conn,None,f,f.name,'textbook',[],None,True)
    if row['status'] in ('partial','failed'):
        conn.execute("DELETE FROM m_pages WHERE doc_id=? AND status='failed'",(row['id'],));conn.execute("UPDATE m_docs SET status='queued' WHERE id=?",(row['id'],));conn.commit()
    work(dbpath(conn),row['id'],row['version'])
    return get(conn,None,row['id'])


def main():
    cli=argparse.ArgumentParser();sub=cli.add_subparsers(dest='cmd',required=True)
    imp=sub.add_parser('import-books');imp.add_argument('--upper',type=Path);imp.add_argument('--lower',type=Path)
    args=cli.parse_args()
    if not args.upper and not args.lower:cli.error('请指定 --upper 或 --lower。')
    with contextlib.closing(connect()) as conn:
        conn.execute('PRAGMA journal_mode=WAL');init(conn)
        for side in ('upper','lower'):
            f=getattr(args,side)
            if f:
                row=import_book(conn,f,side);print(json.dumps(row,ensure_ascii=False))
                if row['status'] not in ('ready','processing'):raise SystemExit(1)


if __name__=='__main__':main()
