"""Resumable, direct native speed-8 catalogue conversion. Input catalogues are read-only."""
from pathlib import Path
from datetime import datetime
import argparse,collections,concurrent.futures,hashlib,json,os,shutil,subprocess,sys,time,uuid
import yaml
import catalogue_schema as s
ROOT=s.DEST; INPUT=ROOT.parent/'sarga-tool-product-catalogue'; OLD=ROOT.parent/'sarga-product-catalogue'; MIG=s.MIG
ENCODER='ImageMagick 7.1.2-36 / libheif 1.23.7 (lossless quality 100, speed 8, chroma 444, RGB identity CICP 1/13/0/1, depth 8)'
def load(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def snapshot(root):
    return [{'path':p.relative_to(root).as_posix(),'bytes':p.stat().st_size,'mtimeNs':p.stat().st_mtime_ns,'sha256':s.digest(p)} for p in sorted(root.rglob('*')) if p.is_file()]
def safe(p,root):
    p=p.resolve()
    if p==root.resolve() or not p.is_relative_to(root.resolve()):raise ValueError('unsafe '+str(p))
    return p
def convert(b,pillow):
    key=b['id'];original=load(INPUT/'migration/evidence'/f'{key}.json')
    assert original['sourceSha256']==b['source']['sha256'] and original['document']==b['document'] and original['pageCount']==b['pageCount']
    start=time.monotonic()
    p=subprocess.Popen([pillow,'-B','-u',str(ROOT/'tools/encode_speed8_board.py'),'--board',key],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW)
    lines=[]
    for line in p.stdout:
        print(line.rstrip(),flush=True);lines.append(line)
    if p.wait()!=0:raise RuntimeError(''.join(lines[-15:]))
    pages=[]
    for q in original['pages']:
        row=load(MIG/'page-evidence'/key/f'{q["page"]:03}.json');assert row['inputSha256']==q['sha256'] and row['rgb8Sha256']==q['rgb8Sha256'] and row['encoder']==ENCODER
        f=safe(s.board_directory(b)/row['media'],ROOT)
        assert s.digest(f)==row['sha256'] and f.stat().st_size==row['bytes']
        pages.append(row)
    srcdir=safe((INPUT/'src/main/storyboards'/b['document']).parent,INPUT); destdir=safe(s.board_directory(b),ROOT)
    doc=yaml.safe_load((srcdir/'storyboard.yaml').read_text('utf-8'));ref=doc['references'][0]['current']
    data=safe(srcdir/ref['path'],INPUT).read_bytes();assert s.sha(data)==ref['sha256']
    s.atomic(safe(destdir/ref['path'],ROOT),data)
    for panel,page in zip(doc['panels'],pages):
        assert panel['source']['renderedRgb8Sha256']==page['rgb8Sha256'] and panel['source']['mediaSha256']==page['inputSha256'] and panel['image']==page['media']
        panel['source']['mediaSha256']=page['sha256']
    doc['source']['conversion']['encoder']=ENCODER
    doc['source']['conversion']['input']='verified prior 300-DPI RGB8 raster from read-only speed-4 catalogue'
    doc['source']['conversion']['verification']='Independent Pillow/libavif decoded RGB8 SHA-256 exactly matches original raster; dimensions identical'
    s.yaml_write(destdir/'storyboard.yaml',doc)
    report={'status':'verified','id':key,'source':original['source'],'sourceSha256':original['sourceSha256'],'document':original['document'],'pageCount':len(pages),'pages':pages,'verifiedAt':s.now(),'elapsedSeconds':round(time.monotonic()-start,2),'encoder':ENCODER,'input':'verified speed4 AVIF'}
    s.json_write(s.report_path(b),report);s.json_write(MIG/'independent-evidence'/f'{key}.json',{'status':'verified','id':key,'pageCount':len(pages),'reportSha256':s.digest(s.report_path(b)),'decoder':pages[0]['decoder'],'checkedAt':s.now()})
    return report
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--pillow',required=True);ap.add_argument('--workers',type=int,default=8);a=ap.parse_args()
    assert ROOT.name=='sarga-tool-product-catalogue-speed8' and ROOT.resolve()!=INPUT.resolve() and INPUT.is_dir()
    inv=s.inventory();assert inv['pdfCount']==406 and inv['pageCount']==3864
    lock=MIG/'run-lock.json'
    with lock.open('x',encoding='utf-8') as f:json.dump({'pid':os.getpid(),'started':s.now()},f)
    began=s.now();start=time.monotonic();reports={};failures={}
    history_path=MIG/'run-history.json'
    history=load(history_path) if history_path.exists() else {'runs':[]}
    history['runs'].append({'started':began,'pid':os.getpid(),'workers':a.workers});s.json_write(history_path,history)
    def progress(status,source_ok=None,backup_ok=None,input_ok=None):
        s.library(inv,reports);s.tracker(inv,reports,failures,status,source_ok)
        rows=list((MIG/'page-evidence').rglob('*.json'));p=load(MIG/'progress.json')
        p.update({'encoder':ENCODER,'inputCatalogue':str(INPUT),'pageEvidenceCount':len(rows),'speed4Unchanged':input_ok,'backupUnchanged':backup_ok,'runStarted':began,'runElapsedSeconds':round(time.monotonic()-start,2),'workers':a.workers})
        s.json_write(MIG/'progress.json',p)
        with s.TRACKER.open('a',encoding='utf-8') as f:f.write(f'\n## Speed-8 run\n\n- Encoder: {ENCODER}\n- Read-only input: {INPUT}\n- Independently verified pages: {len(rows)}/3864\n- Run elapsed seconds: {p["runElapsedSeconds"]}\n- Speed4 input unchanged: {input_ok}\n')
        print('PROGRESS',status,len(reports),len(rows),'elapsed',p['runElapsedSeconds'],flush=True)
    try:
        # Preserve a before snapshot for the full input tree. Other original trees have verified inventories.
        before=MIG/'speed4-inventory.json'
        progress('inventory verification')
        if not before.exists():s.json_write(before,{'root':str(INPUT),'files':snapshot(INPUT),'created':s.now()})
        profile=load(ROOT/'runtime/imagemagick-7.1.2-36/sarga-profile.json')
        assert s.digest(ROOT/'runtime/imagemagick-7.1.2-36/magick.exe')==profile['application']['sha256']
        assert s.digest(ROOT/'runtime/imagemagick-7.1.2-36/policy.xml')==profile['policy']['sha256']
        for b in inv['boards']:
            r=s.get_report(b)
            if r and r['status']=='verified' and r['encoder']==ENCODER and (s.board_directory(b)/'storyboard.yaml').is_file() and (MIG/'independent-evidence'/f'{b["id"]}.json').is_file() and all((s.board_directory(b)/q['media']).is_file() and s.digest(s.board_directory(b)/q['media'])==q['sha256'] for q in r['pages']):reports[b['id']]=r
        progress('conversion running')
        encode_start=time.monotonic();jobs=[b for b in inv['boards'] if b['id'] not in reports]
        with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
            futures={pool.submit(convert,b,a.pillow):b for b in jobs};pending=set(futures)
            while pending:
                done,pending=concurrent.futures.wait(pending,timeout=20,return_when=concurrent.futures.FIRST_COMPLETED)
                for f in done:
                    b=futures[f]
                    try:r=f.result();reports[b['id']]=r;print('VERIFIED BOARD',len(reports),b['id'],flush=True)
                    except Exception as e:failures[b['id']]=str(e);print('FAILED',b['id'],str(e),flush=True)
                progress('conversion running')
        encode_elapsed=time.monotonic()-encode_start
        if failures or len(reports)!=406:
            progress('incomplete / failures')
            raise RuntimeError(f'{len(failures)} failed boards; {len(reports)}/406 complete')
        progress('final integrity verification')
        source_ok=s.file_snapshot()==inv['sourceFiles']
        backup_ok=snapshot(OLD)==load(MIG/'backup-inventory.json')['files']
        input_ok=snapshot(INPUT)==load(before)['files']
        s.json_write(MIG/'source-integrity.json',{'checkedAt':s.now(),'sourceFileCount':len(inv['sourceFiles']),'unchanged':source_ok})
        s.json_write(MIG/'backup-integrity.json',{'checkedAt':s.now(),'backupFileCount':len(load(MIG/'backup-inventory.json')['files']),'unchanged':backup_ok})
        s.json_write(MIG/'speed4-integrity.json',{'checkedAt':s.now(),'inputFileCount':len(load(before)['files']),'unchanged':input_ok})
        assert source_ok and backup_ok and input_ok,'Source catalogue integrity mismatch'
        validation=s.validate(inv,reports)
        subprocess.run([sys.executable,'-B',str(ROOT/'tools/verify_structure.py')],cwd=ROOT,check=True)
        s.json_write(MIG/'validation.json',dict(validation,status='complete and verified',sourceUnchanged=source_ok,backupUnchanged=backup_ok,speed4Unchanged=input_ok))
        pages=[x for r in reports.values() for x in r['pages']]
        oldpages=[x for f in (INPUT/'migration/evidence').glob('*.json') for x in load(f)['pages']]
        old_start=load(INPUT/'migration/run-lock-interrupted-20261229-230704.json')['started']
        old_end=load(INPUT/'migration/progress.json')['updated']
        comparison={'speed4':{'boards':406,'pages':len(oldpages),'avifBytes':sum(x['bytes'] for x in oldpages),'firstStarted':old_start,'completed':old_end,'elapsedIncludingInterruptionsSeconds':(datetime.fromisoformat(old_end)-datetime.fromisoformat(old_start)).total_seconds(),'sumRecordedPageSeconds':sum(x.get('seconds',0) for x in oldpages)},'speed8':{'boards':len(reports),'pages':len(pages),'avifBytes':sum(x['bytes'] for x in pages),'runStarted':began,'completed':s.now(),'runElapsedSeconds':round(time.monotonic()-start,2),'encodingAndVerificationPhaseSeconds':round(encode_elapsed,2),'sumRecordedPageSeconds':sum(x['seconds'] for x in pages),'sumEncoderSeconds':sum(x['encodeSeconds'] for x in pages),'directPages':sum(x['inputMode'].startswith('direct') for x in pages),'fallbackPages':sum(x['inputMode'].startswith('fallback') for x in pages),'workers':a.workers},'quality':{'exactRGB8Matches':len(pages),'resolutionMatches':len(pages),'missingPages':3864-len(pages)},'inputIntegrity':{'original':source_ok,'sharpBackup':backup_ok,'speed4':input_ok},'timeQualification':'Speed4 wall-clock includes interruptions, and the original workflow had PNG intermediates and PDF rendering for additional boards. Speed8 reads verified AVIF input directly. For fair encoder-only speed comparison use the controlled 28-page benchmark. If resumed, speed8 runElapsedSeconds is the final run only; history and page timings remain available.'}
        s.json_write(MIG/'comparison.json',comparison)
        progress('complete and verified',source_ok,backup_ok,input_ok)
        print('COMPLETE',json.dumps(comparison),flush=True)
        history['runs'][-1].update({'completed':s.now(),'elapsedSeconds':round(time.monotonic()-start,2),'status':'complete'});s.json_write(history_path,history)
    except BaseException as e:
        history['runs'][-1].update({'ended':s.now(),'elapsedSeconds':round(time.monotonic()-start,2),'status':'failed','error':str(e)});s.json_write(history_path,history);raise
    finally:lock.unlink(missing_ok=True)
if __name__=='__main__':main()
