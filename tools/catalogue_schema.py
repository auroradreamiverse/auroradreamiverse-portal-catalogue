"""Read-only PDF -> standalone Sarga Presentation catalogue, resumable and verified."""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import time
from urllib.parse import quote
from collections import Counter
from datetime import datetime
from pathlib import Path

import pymupdf
import yaml

DEST = Path(__file__).resolve().parents[1]
SRC = DEST.parent / 'product-catalogue'
BOARD_ROOT = DEST / 'src' / 'main' / 'storyboards'
MIG = DEST / 'migration'
TRACKER = DEST / 'CONVERSION-TRACKER.md'
INV = MIG / 'source-inventory.json'
REPORTS = MIG / 'evidence'
DPI = 300
VERSION = '1.0.0'
LIB_ID = 'artwork.aurora.product-catalogue.storyboards'
CHARACTERS = {'Athletes','Babies_and_Children','Everyday_Roles','Fantasy_humanoids',
              'Fantasy_Settlement_Roles','Heroes','Historical_Character_Archetypes',
              'Military_and_Tactical_Roles','Modular_Character_Components','Performers',
              'Public_Services_and_Care','Science_Fiction_Crew_and_Settlers','SuperHero',
              'Survival_and_Expedition_Roles','Teenagers_and_Adults','Trades_and_Production'}
FAMILY = {'Birds','Fish','Insects','Mammals','Reptiles'}


def now(): return datetime.now().astimezone().isoformat(timespec='seconds')


def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f, 'sha256').hexdigest()


def sha(b): return hashlib.sha256(b).hexdigest()


def slug(s): return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')


def atomic(p, data):
    if not p.resolve().is_relative_to(DEST.resolve()): raise RuntimeError(f'Write outside destination: {p}')
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + '.tmp')
    tmp.write_bytes(data)
    os.replace(tmp, p)


def json_write(p, obj): atomic(p, (json.dumps(obj, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


def yaml_write(p, obj): atomic(p, yaml.safe_dump(obj, allow_unicode=True, sort_keys=False, explicit_start=True, width=110).encode('utf-8'))


def file_snapshot():
    # File content, length, and mtime of every source file, including non-PDF material.
    result = []
    for p in sorted(SRC.rglob('*')):
        if not p.is_file(): continue
        s = p.stat()
        result.append({'path':p.relative_to(SRC).as_posix(), 'bytes':s.st_size,
                       'mtimeNs':s.st_mtime_ns, 'sha256':digest(p)})
    return result


def metadata_for(rel):
    stem = Path(rel).stem
    m = re.fullmatch(r'(.+?)_(\d+)_(.+?)_Storyboard', stem, re.I)
    if not m: raise ValueError(f'Unexpected filename: {rel}')
    category, number, name = m.groups()
    kind = 'characters' if category in CHARACTERS else 'robots' if 'robots' in category.lower() or category == 'Fictional_robot_characters' else 'creatures'
    family, _, subgroup = category.partition('_')
    catpath = f'{slug(family)}/{slug(subgroup)}' if family in FAMILY and subgroup else slug(category)
    module = f'{kind}/{catpath}'
    board_id = slug(f'{category}-{number}-{name}')
    title = name.replace('_', ' ')
    subject = {'namespace': f'artwork.aurora.product-catalogue.{kind}', 'id':board_id, 'version':VERSION}
    return {'category':category,'moduleId':module,'id':board_id,'title':title,
            'subject':subject,'type':'sarga.storyboard.technical-design' if category == 'Modular_Character_Components' else 'sarga.storyboard.character-design',
            'aspect':'design/whole','document':f'{module}/{board_id}/{VERSION}/storyboard.yaml'}


def inventory():
    if INV.exists(): return json.loads(INV.read_text(encoding='utf-8'))
    print('Hashing the entire read-only source tree...', flush=True)
    snapshot = file_snapshot()
    boards = []
    for f in snapshot:
        if not f['path'].lower().endswith('.pdf'): continue
        with pymupdf.open(SRC / f['path']) as doc:
            if doc.needs_pass or len(doc) == 0: raise ValueError(f"Unreadable PDF: {f['path']}")
            pages = [{'number':i+1, 'points':[round(page.rect.width,5),round(page.rect.height,5)],
                      'rotation':page.rotation} for i,page in enumerate(doc)]
        boards.append({**metadata_for(f['path']), 'source':f, 'pages':pages, 'pageCount':len(pages)})
    if len({x['id'] for x in boards}) != len(boards): raise ValueError('Duplicate board IDs')
    result = {'schema':1,'created':now(),'sourceRoot':str(SRC),'sourceFiles':snapshot,'boards':boards,
              'pdfCount':len(boards),'pageCount':sum(x['pageCount'] for x in boards), 'renderDpi':DPI}
    json_write(INV,result)
    print(f"Inventory: {len(boards)} PDFs, {result['pageCount']} pages, {len(snapshot)} total source files",flush=True)
    return result


def report_path(board): return REPORTS / (board['id']+'.json')


def board_directory(board): return (BOARD_ROOT/board['document']).parent


def get_report(board):
    p = report_path(board)
    if p.exists(): return json.loads(p.read_text(encoding='utf-8'))
    return None


def page_title(page, n):
    lines = [line.strip() for line in page.get_text().splitlines() if line.strip()]
    # Catalogue PDFs place the document and page heading after the running series/section headings.
    meaningful = next((x for x in lines[2:6] if len(x) > 5 and not re.fullmatch(r'[\d /]+',x)), '')
    return f'Page {n:02d}: {meaningful[:160]}' if meaningful else f'Page {n:02d}'


def write_board(board, pages):
    directory = board_directory(board)
    attachments = directory/'media'/'attachments'
    text = {'sourcePdf':board['source']['path'],'sourcePdfSha256':board['source']['sha256'],
            'pages':[{'number':p['page'],'heading':p['title'],'text':p['text']} for p in pages]}
    attachment=attachments/'source-page-text.json'
    json_write(attachment,text)
    groups=[]; panels=[]
    for p in pages:
        n=p['page']; gid=f'group-root-page-{n:03d}'
        groups.append({'id':gid,'title':p['title'],'parent':None,'description':''})
        panels.append({'id':f'entry-{n:04d}-page-{n:03d}-image','group':gid,'image':p['media'],
                       'caption':p['title'],'notes':{'action':'Complete original PDF page, rendered uncropped. Static design reference; no animation timing inferred.'},
                       'source':{'pdfPage':n,'originalSha256':board['source']['sha256'],
                                 'renderedRgb8Sha256':p['rgb8Sha256'],'mediaSha256':p['sha256'],
                                 'width':p['width'],'height':p['height'],'renderDpi':DPI}})
    description=f"{board['title']} — original {board['category'].replace('_',' ')} production storyboard. All {len(pages)} source PDF pages in original order."
    meta={'id':board['id'],'title':board['title'],'description':description,'version':VERSION,
          'kind':'designBoard','purpose':description,'subject':board['subject'],'type':board['type'],
          'aspect':board['aspect'],'tags':['product-catalogue','visual-development','production-reference',slug(board['category'])],
          'phase':'visual_development','format':{'resolution':{'width':pages[0]['width'],'height':pages[0]['height']},
                                                'aspect_ratio':f"{pages[0]['width']}:{pages[0]['height']}"}}
    attachment_hash=digest(attachment)
    qualified=f"{LIB_ID}/{quote(board['moduleId'],safe='')}/{quote(board['id'],safe='')}/{VERSION}"
    obj={'schemaVersion':3,'metadata':meta,'groups':groups,'panels':panels,'timing':{'mode':'static'},
         'references':[{'id':'source-pdf-page-text','role':'technical','description':'Searchable text extracted from the original PDF, page by page.',
                        'media':{'uri':'storyboard-attachment://local/source-page-text.json','sha256':attachment_hash,'mime_type':'application/json'},
                        'current':{'boardId':qualified,'path':'media/attachments/source-page-text.json','sha256':attachment_hash,'mimeType':'application/json'}}],
         'source':{'pdf':{'path':board['source']['path'],'sha256':board['source']['sha256'],'pageCount':len(pages)},
                   'conversion':{'renderDpi':DPI,'renderColor':'RGB8','renderer':'PyMuPDF '+pymupdf.__version__,
                                 'encoder':'ImageMagick 7.1.2-36 / libheif lossless 4:4:4 (speed 4; direct native runtime)','verification':'RGB8 decoded bytes exactly equal to rendered bytes'}}}
    yaml_write(directory/'storyboard.yaml',obj)


def library(inv, reports):
    boards=[]; modules={}
    for b in inv['boards']:
        if b['id'] not in reports: continue
        modules[b['moduleId']]={'id':b['moduleId'],'title':b['category'].replace('_',' ')}
        boards.append({k:b[k] for k in ('moduleId','id','title','subject','type','aspect','document')}|{'version':VERSION,'cover':'media/page-001.avif'})
    yaml_write(BOARD_ROOT/'library.yaml', {'schemaVersion':2,'library':{'id':LIB_ID,'title':'Aurora Dreamiverse — Product Catalogue'},
                                           'modules':sorted(modules.values(),key=lambda x:x['id']),'boards':boards})


def tracker(inv,reports,failures,status,source_verified=None):
    total=inv['pdfCount']; done=len(reports); pages=sum(r['pageCount'] for r in reports.values()); bytes_=sum(p['bytes'] for r in reports.values() for p in r['pages'])
    data={'updated':now(),'status':status,'source':str(SRC),'destination':str(DEST),'boardsTotal':total,'boardsVerified':done,
          'pagesTotal':inv['pageCount'],'pagesVerified':pages,'avifBytes':bytes_,'failed':failures,'sourceUnchanged':source_verified,
          'renderDpi':DPI,'losslessCheck':'exact RGB8 decode equality for every completed page'}
    json_write(MIG/'progress.json',data)
    categories=Counter(x['category'] for x in inv['boards']); completed=Counter(x['category'] for x in inv['boards'] if x['id'] in reports)
    rows=[f'| {k.replace("_"," ")} | {completed[k]} | {categories[k]} |' for k in sorted(categories)]
    lines=['# Sarga product catalogue migration tracker','',f'Updated: {data["updated"]}',f'Status: **{status}**','',
           f'- Source (read only): `{SRC}`',f'- Destination: `{DEST}`',
           f'- Boards verified: **{done}/{total}**',f'- Pages/AVIFs verified: **{pages}/{inv["pageCount"]}**',
           f'- AVIF storage: {bytes_/1024**3:.2f} GiB',f'- Failures: {len(failures)}',
           f'- Full source-tree final hash comparison: {"passed" if source_verified is True else "FAILED" if source_verified is False else "pending"}',
           '- Rendering: 300 DPI full PDF page in RGB8; lossless 4:4:4 AVIF; no crop or post-render resampling.',
           '- Standalone schema 2 library / schema 3 storyboard documents; PDF page order preserved; static timing.',
           '', '## Category progress','','| Category | Verified | Total |','|---|---:|---:|',*rows,'',
           '## Detailed tracking','', '- `migration/source-inventory.json`: pre-migration SHA-256, page inventory and source file metadata.',
           '- `migration/progress.json`: live totals and failures.', '- `migration/board-progress.csv`: one status row per PDF.',
           '- `migration/evidence/`: per-board per-page SHA-256, dimensions and conversion verification.',
           '- `tools/convert_catalogue_magick.py`: resumable converter, never writes to the source directory.']
    if failures: lines+=['','## Failures',*['- '+k+': '+v for k,v in failures.items()]]
    atomic(TRACKER, ('\n'.join(lines)+'\n').encode('utf-8'))
    import io
    buf=io.StringIO(newline=''); writer=csv.writer(buf); writer.writerow(['source_pdf','category','board_id','pages','status','error'])
    for b in inv['boards']:
        key=b['id']; writer.writerow([b['source']['path'],b['category'],key,b['pageCount'],'verified' if key in reports else 'failed' if key in failures else 'pending',failures.get(key,'')])
    atomic(MIG/'board-progress.csv',buf.getvalue().encode('utf-8-sig'))


def validate(inv,reports):
    lib=yaml.safe_load((BOARD_ROOT/'library.yaml').read_text(encoding='utf-8'))
    assert lib['schemaVersion']==2 and len(lib['boards'])==len(reports)
    expected=set()
    for row in lib['boards']:
        d=BOARD_ROOT/row['document']; doc=yaml.safe_load(d.read_text(encoding='utf8')); report=reports[row['id']]
        assert doc['schemaVersion']==3 and doc['metadata']['id']==row['id'] and doc['metadata']['version']==row['version']
        assert len(doc['groups'])==len(doc['panels'])==report['pageCount']
        assert len({p['id'] for p in doc['panels']})==report['pageCount']
        assert doc['timing']=={'mode':'static'}
        for i,(panel,p) in enumerate(zip(doc['panels'],report['pages']),1):
            f=d.parent/panel['image']; assert p['page']==i and panel['image']==p['media'] and digest(f)==p['sha256']
            assert panel['source']['mediaSha256']==p['sha256'] and panel['source']['renderedRgb8Sha256']==p['rgb8Sha256']
            expected.add(f.resolve())
        assert (d.parent/row['cover']).is_file()
    actual={p.resolve() for p in BOARD_ROOT.rglob('*.avif')}
    # During partial runs, unlisted AVIF files can exist for incomplete boards; final check forbids extras.
    if len(reports)==inv['pdfCount']: assert actual==expected and len(actual)==inv['pageCount']
    return {'boardDocuments':len(lib['boards']),'modules':len(lib['modules']),'verifiedMedia':len(expected),'actualMedia':len(actual)}
