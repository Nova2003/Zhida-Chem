import json
import sqlite3

import pytest
from docx import Document
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

import materials
from materials_layout import UPPER_SHA, section_at
import materials_parse as parse


@pytest.fixture
def db(tmp_path,monkeypatch):
    c=sqlite3.connect(tmp_path/'app.sqlite3');c.row_factory=sqlite3.Row
    materials.init(c)
    # Exercise the same durable worker synchronously, avoiding polling races.
    monkeypatch.setattr(materials,'enqueue',lambda conn,i,v:materials.work(materials.dbpath(conn),i,v))
    yield c
    c.close()


def test_office_structure_and_notes(tmp_path):
    deck=Presentation();s=deck.slides.add_slide(deck.slide_layouts[1]);s.shapes.title.text='构象'
    s.placeholders[1].text='旋转与二面角';s.notes_slide.notes_text_frame.text='课堂说明'
    img=tmp_path/'photo.png';Image.new('RGB',(40,20),'blue').save(img)
    s.shapes.add_picture(str(img),Inches(1),Inches(2),width=Inches(2))
    s2=deck.slides.add_slide(deck.slide_layouts[1]);s2.shapes.title.text='复习'
    slides=tmp_path/'讲义.pptx';deck.save(slides);parse.validate(slides,'.pptx')
    p,q=list(parse.slides(slides));assert (p['heading'],q['heading'])==('构象','复习')
    assert len(p['images'])==1 and 0 < p['images'][0][2] <= 1
    assert any(b['kind']=='notes' and b['text']=='课堂说明' for b in p['blocks'])

    word=Document();word.add_heading('第一个标题',1);word.add_heading('课堂问题',2)
    word.add_paragraph('文字题');table=word.add_table(rows=1,cols=2)
    table.cell(0,0).text='现象';table.cell(0,1).text='记录';path=tmp_path/'教案.docx';word.save(path)
    p,q=list(parse.word_pages(path));assert p['heading']=='第一个标题 / 课堂问题'
    assert q['blocks'][0]['kind']=='table' and '记录' in q['blocks'][0]['text']


def test_chapter_and_version_isolation(db,tmp_path):
    src=tmp_path/'资料.md';src.write_text('# 结构\n\n教材与本课程采用的定义一致。\n')
    def imported():return materials.upload(db,41,src,src.name,'teacher',['1'])
    a=imported();did=a['id'];assert imported()['id']==did
    assert not list(materials.candidates(db,41,{'1','1.1','1.2','1.3'}))
    allowed=set(materials.NODES)
    assert not list(materials.candidates(db,42,allowed))
    rows=list(materials.candidates(db,41,allowed));assert len(rows)==1 and rows[0]['quality']==''
    assert rows[0]['location']=='结构 · 段落 1'
    page=db.execute('select raw from m_pages where doc_id=?',(did,)).fetchone()[0]
    assert rows[0]['text']==page[rows[0]['start']:rows[0]['end']]
    materials.update(db,41,did,chapters=['1.2','2.1'])
    assert not list(materials.candidates(db,41,{'1.2'}))
    src.write_text('第二版的独立段落。')
    materials.upload(db,41,src,src.name,'personal',[],doc_id=did)
    assert materials.get(db,41,did)['chapters']==['1.2','2.1']
    assert materials.get(db,41,did)['kind']=='teacher'
    assert not materials.available(db,41,did,1)
    with pytest.raises(FileNotFoundError):materials.file(db,42,did)
    path,_=materials.file(db,41,did);materials.delete(db,41,did)
    assert not path.exists() and not list(materials.candidates(db,41,allowed))


def test_scan_boundary_and_session_recovery(db,tmp_path):
    assert section_at(UPPER_SHA,25,[.25,.12,.86,.2])=='1.4'
    assert section_at(UPPER_SHA,25,[.25,.75,.86,.83])=='1'
    assert section_at(UPPER_SHA,25,[.25,.69,.86,.73])=='1'
    src=tmp_path/'恢复测试.txt';src.write_text('已有第一段。\n\n中断后第二段。')
    doc=materials.prepare(db,17,src,src.name,'personal',['1.4'],None)
    # Simulate termination after the first committed unit, before the job finishes.
    p=next(parse.text_pages(src))
    _,count=materials.write_page(db,doc,p,'')
    db.execute("UPDATE m_docs SET status='processing',done=1,total=2,chunk_count=? WHERE id=?",(count,doc['id']));db.commit()
    old=db.execute('SELECT id FROM m_chunks').fetchone()[0];materials.recover(db)
    new=materials.get(db,17,doc['id'])
    assert new['status']=='ready' and new['chunks']==2
    assert db.execute('SELECT COUNT(*) FROM m_chunks WHERE id=?',(old,)).fetchone()[0]==1
