"""Verified chapter openings in the two specific user-supplied scans (one-based)."""
import bisect
import json
import re
from pathlib import Path

CATALOG = json.loads((Path(__file__).parent/'catalog.json').read_text())
NODES = {r['id']:r for r in CATALOG}
UPPER_SHA = '44ae5c4434ab2e379da6920e0c9209da84178f9dde95d0495bafa032bbd01c13'
LOWER_SHA = '0674cacecdaf4c063abda6ce1f3a8c9bf011277162add0c875afaecee8698cb4'
BOOKS = {
    UPPER_SHA: ('上册',[1,29,69,113,137,216,278,336,396,452,519,552,612]),
    LOWER_SHA: ('下册',[10,57,106,157,203,246,300,335,376,409,442,477,514,553])}
# Printed page numbers at chapter openings independently transcribed from the lower TOC.
LOWER_PRINT = [661,706,753,804,848,889,943,978,1019,1052,1085,1120,1157,1196]
RX = re.compile(r'^\s*(\d{1,2})\s*[.．]\s*(\d{1,2})(?=[^\d]|$)')
def chapter_for(sha,n):
    if sha not in BOOKS: return ''
    vol,starts=BOOKS[sha]
    if vol=='下册' and (n<10 or n>=592):return ''
    return str(bisect.bisect_right(starts,n)+(13 if vol=='下册' else 0))


def printed_number(sha,n,rows):
    if sha==UPPER_SHA and n==71:return 71  # Directly verified on the original figure page.
    if sha==LOWER_SHA:
        starts=BOOKS[sha][1]
        if n in starts:return LOWER_PRINT[starts.index(n)]
        if n==205:return 848
        if n<10 or n>=592:return None
    if sha not in BOOKS:return None
    lo,hi=(max(1,n-8),n+5) if sha==UPPER_SHA else (n+637,n+654)
    for r in rows:
        x,y,rgt,_=r['bbox']
        if y>.098:continue
        s=r['text'].replace(' ','')
        matches=[]
        if x<.3: matches+=re.findall(r'^(\d{1,4})(?:[|丨I]?(?:第|$)|[|丨I])',s)
        if rgt>.73: matches+=re.findall(r'(?:[|丨I]|^)(\d{1,4})$',s)
        for digits in matches:
            if lo<=int(digits)<=hi:return int(digits)
    return None


def section_number(s,chapter):
    m=RX.match(s)
    if m and m[1]==chapter:
        v=m[1]+'.'+str(int(m[2]))
        return v if v in NODES else ''
    return ''


def chapter_path(c):
    if not c:return ''
    node=NODES[c];parent=node['parent_id']
    if parent:return f"第{parent}章《{NODES[parent]['title']}》 · {c}《{node['title']}》"
    return f"第{c}章《{node['title']}》"


def section_at(sha, page, bbox):
    """Use vetted headings in this exact scan. Mixed blocks and chapter-wide exercises stay at chapter level."""
    chapter = chapter_for(sha,page)
    if not chapter or not bbox:return chapter
    if sha==LOWER_SHA:
        page={201:199,202:200,205:203,206:204,585:583,586:584}.get(page,page)
    def at(y):
        if [page,y]>=NODES[chapter]['end_sections']:return chapter
        active=chapter
        for key,start in SECTION_STARTS[chapter]:
            if [page,y+.004]<start:break
            active=key
        return active
    start,end=at(bbox[1]),at(max(bbox[1],bbox[3]-.004))
    return start if start==end else chapter


SECTION_STARTS={node['id']: [(child['id'],child['start']) for child in CATALOG if child['parent_id']==node['id']]
                for node in CATALOG if not node['parent_id']}


def classify(rows,chapter,old_section='',book=False):
    """Read boundaries inside the physical page. Don't merge separate columns or graphical labels."""
    out=[];section=old_section
    if section.split('.')[0]!=chapter:section=''
    for i,r in enumerate(rows):
        s=r['text'].strip()
        if not s:continue
        box=r['bbox'];x,y,rgt,b=box
        head=book and y<.098
        if head:continue
        sec=section_number(s,chapter) if chapter else ''
        if sec and len(s)<105:
            # Only promote a section when there is corresponding heading text (OCR often splits number and title).
            tok=lambda t:re.sub(r'[^\u3400-\u9fffA-Za-z0-9]','',t).lower()
            title=tok(NODES[sec]['title']);line=tok(s)
            for nxt in rows[i+1:i+3]:
                if abs(nxt['bbox'][1]-y)<.026:line+=tok(nxt['text'])
            if title and any(title[j:j+min(3,len(title))] in line for j in range(max(1,len(title)-2))):
                if not section or int(sec.split('.')[1])>=int(section.split('.')[1]):
                    section=sec
        c=section or chapter
        if re.search(r'章末习题|复习本章的指导提纲|英汉对照词汇|拓展阅读',s) and len(s)<26:
            section='';c=chapter
        han=len(re.findall(r'[\u3400-\u9fff]',s))
        if re.match(r'^(图|表)\s*\d+[.－–-]\s*\d+',s):kind='caption'
        elif book and (han<=2 and len(s)<42):kind='graphic'
        elif book and re.match(r'^(?:例题|例|问题|习题)\s*\d+',s):kind='example'
        elif book and (x>.75 and rgt-x<.24 or rgt<.26):kind='sidebar'
        else:kind='body'
        prev=out[-1] if out else None
        if prev:
            px,py,pr,pb=prev['_last']
            inter=min(rgt,pr)-max(x,px)
            close=(b>py and -.009<=y-pb<=.022 and inter>min(rgt-x,pr-px)*.55)
            same=prev['chapter']==c and kind==prev['kind'] and kind in {'body','example','sidebar'}
            if close and same and len(prev['text'])+len(s)<620 and not (s[:2].isspace() or sec):
                prev['text']+='\n'+s;prev['_last']=box
                prev['bbox']=[min(prev['bbox'][0],x), min(prev['bbox'][1],y),max(prev['bbox'][2],rgt),max(prev['bbox'][3],b)]
                if r.get('conf') is not None:prev['conf']=min(prev.get('conf',1) or 0,r['conf'])
                continue
        out.append(dict(text=s,bbox=list(box),kind=kind,chapter=c,heading='',conf=r.get('conf'),_last=box))
    return out,section


def windows(text,maxlen=420):
    """Use complete sentences/lines when feasible and overlap a trailing sentence across long paragraphs."""
    start=0
    while start<len(text):
        end=min(start+maxlen,len(text))
        if end<len(text):
            cuts=list(re.finditer(r'[。！？；\n]',text[start+110:end]))
            if cuts:end=start+110+cuts[-1].end()
        yield start,end
        if end>=len(text):return
        marks=list(re.finditer(r'[。！？；\n]',text[start:end-1]))
        prev=start+marks[-1].end() if marks else end
        start=prev if end-80<prev<end else end
