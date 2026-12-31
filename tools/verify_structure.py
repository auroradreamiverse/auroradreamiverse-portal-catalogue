"""Final static validation of the complete standalone Sarga Presentation catalogue."""
import hashlib,json
from pathlib import Path
from urllib.parse import quote
import yaml

ROOT=Path(__file__).resolve().parents[1]
BOARD=ROOT/'src/main/storyboards'
MIG=ROOT/'migration'


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def check(condition,message):
    if not condition: raise ValueError(message)


def main():
    inv=read(MIG/'source-inventory.json')
    libfile=BOARD/'library.yaml';lib=yaml.safe_load(libfile.read_text(encoding='utf-8'))
    check(lib['schemaVersion']==2,'Incorrect catalogue schema')
    check(libfile.stat().st_size<4*1024*1024,'Catalogue exceeds the Sarga reader limit')
    check(len(lib['boards'])==inv['pdfCount'],'Incomplete catalogue')
    expected={b['id']:b for b in inv['boards']};modules={m['id'] for m in lib['modules']}
    check(len(modules)==len(lib['modules'])==len({b['moduleId'] for b in inv['boards']}),'Module coverage/uniqueness')
    images=set();documents=set();seen=set();attachment_count=0;independent_count=0
    for row in lib['boards']:
        key=row['id'];b=expected[key]
        check(key not in seen and row['moduleId'] in modules,'Duplicate board or unknown module: '+key);seen.add(key)
        check(all(row[k]==b[k] for k in ('moduleId','id','title','subject','type','aspect','document')), 'Catalogue entry mismatch: '+key)
        path=BOARD/row['document']; directory=path.parent;documents.add(path.resolve())
        check(path.stat().st_size<4*1024*1024,'Storyboard exceeds Sarga reader limit: '+key)
        doc=yaml.safe_load(path.read_text(encoding='utf-8'));meta=doc['metadata']; reportfile=MIG/'evidence'/f'{key}.json';report=read(reportfile)
        check(doc['schemaVersion']==3 and all(meta[k]==row[k] for k in ('id','title','version','subject','type','aspect')),'Document metadata mismatch: '+key)
        check(doc['timing']=={'mode':'static'},'Unexpected authored timing: '+key)
        check(len(doc['groups'])==len(doc['panels'])==report['pageCount']==b['pageCount'],'Page coverage mismatch: '+key)
        check(doc['source']['pdf']['sha256']==b['source']['sha256']==report['sourceSha256'],'Source provenance mismatch: '+key)
        groupids={x['id'] for x in doc['groups']};panelids={x['id'] for x in doc['panels']}
        check(len(groupids)==len(panelids)==b['pageCount'] and not groupids.intersection(panelids),'Duplicate group/panel IDs: '+key)
        for n,(p,e) in enumerate(zip(doc['panels'],report['pages']),1):
            check(p['group'] in groupids and e['page']==p['source']['pdfPage']==n,'Panel ordering/group mismatch: '+key)
            check(p['image']==e['media']==f'media/page-{n:03d}.avif','Panel media mismatch: '+key)
            f=(directory/p['image']).resolve();check(directory.resolve() in f.parents and f.is_file(),'Unsafe or missing media: '+key)
            check(p['source']['mediaSha256']==e['sha256'] and p['source']['renderedRgb8Sha256']==e['rgb8Sha256'],'Media provenance mismatch: '+key)
            check(p['source']['width']==e['width'] and p['source']['height']==e['height'],'Dimension mismatch: '+key)
            images.add(f)
        check(row['cover']==doc['panels'][0]['image'],'Cover mismatch: '+key)
        ref=doc['references'][0];attach=directory/ref['current']['path'];actual=sha(attach)
        check(ref['media']['sha256']==ref['current']['sha256']==actual,'Attachment digest mismatch: '+key)
        check(ref['current']['boardId']==f"{lib['library']['id']}/{quote(row['moduleId'],safe='')}/{quote(key,safe='')}/{row['version']}", 'Attachment board reference mismatch: '+key)
        att=read(attach);check(att['sourcePdfSha256']==b['source']['sha256'] and [p['number'] for p in att['pages']]==list(range(1,b['pageCount']+1)), 'Attachment provenance or coverage mismatch: '+key)
        attachment_count+=1
        independent=read(MIG/'independent-evidence'/f'{key}.json')
        check(independent['status']=='verified' and independent['reportSha256']==sha(reportfile) and independent['pageCount']==b['pageCount'], 'Independent report mismatch: '+key)
        independent_count+=independent['pageCount']
    check(seen==set(expected),'Missing source board')
    check(images=={p.resolve() for p in BOARD.rglob('*.avif')} and len(images)==inv['pageCount'],'AVIF coverage mismatch')
    check(documents=={p.resolve() for p in BOARD.rglob('storyboard.yaml')},'Unexpected storyboard YAML')
    check(independent_count==inv['pageCount'],'Independent audit incomplete')
    source=read(MIG/'source-integrity.json');check(source['unchanged'] and source['sourceFileCount']==len(inv['sourceFiles']),'Source integrity incomplete')
    result={'status':'passed','librarySchemaVersion':2,'storyboardSchemaVersion':3,'boards':len(seen),'modules':len(modules),'orderedPanels':len(images),
            'avifMedia':len(images),'attachments':attachment_count,'independentlyVerifiedPages':independent_count,'unchangedSourceFiles':source['sourceFileCount'],
            'viewerQualification':'Static checks against local Sarga catalogue and storyboard reader schema; no installed Presentation runtime session executed.'}
    (MIG/'final-integrity-report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
