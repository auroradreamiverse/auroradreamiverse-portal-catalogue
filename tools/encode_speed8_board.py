"""Read-only speed-4 verified AVIF -> speed-8 AVIF. Only writes to this new project."""
import argparse,hashlib,json,os,subprocess,time,uuid
from pathlib import Path
from PIL import Image,features
ROOT=Path(__file__).resolve().parents[1]
INPUT=ROOT.parent/'sarga-tool-product-catalogue'
BOARD=ROOT/'src/main/storyboards'
MIG=ROOT/'migration'
MAGICK=ROOT/'runtime/imagemagick-7.1.2-36/magick.exe'
ENCODER='ImageMagick 7.1.2-36 / libheif 1.23.7 (lossless quality 100, speed 8, chroma 444, RGB identity CICP 1/13/0/1, depth 8)'
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def load(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def safe(p,root):
    p=p.resolve()
    if p==root.resolve() or not p.is_relative_to(root.resolve()):raise ValueError('Unsafe path '+str(p))
    return p
def write(p,x):
    p=safe(p,ROOT);p.parent.mkdir(parents=True,exist_ok=True)
    t=p.with_name(p.name+'.tmp');t.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');os.replace(t,p)
def pixels(p):
    with Image.open(p) as im:return im.size,hashlib.sha256(im.convert('RGB').tobytes()).hexdigest()
def main():
    a=argparse.ArgumentParser();a.add_argument('--board',required=True);v=a.parse_args()
    if ROOT.name!='sarga-tool-product-catalogue-speed8' or not features.check('avif'):raise RuntimeError('Invalid target or missing decoder')
    r=load(safe(INPUT/'migration/evidence'/f'{v.board}.json',INPUT));assert r['id']==v.board and r['status']=='verified'
    base=safe((INPUT/'src/main/storyboards'/r['document']).parent,INPUT); dest=safe((BOARD/r['document']).parent,ROOT)
    env=os.environ.copy();env['MAGICK_CONFIGURE_PATH']=str(MAGICK.parent)
    for row in r['pages']:
        t0=time.perf_counter();n=row['page'];src=safe(base/row['media'],INPUT);out=safe(dest/row['media'],ROOT)
        proof=safe(MIG/'page-evidence'/v.board/f'{n:03}.json',ROOT)
        assert sha(src)==row['sha256'] and src.stat().st_size==row['bytes'],f'Speed4 input changed: {src}'
        if proof.exists():
            q=load(proof)
            assert q['inputSha256']==row['sha256'] and q['rgb8Sha256']==row['rgb8Sha256'] and out.is_file() and sha(out)==q['sha256'] and q['encoder']==ENCODER
            continue
        out.parent.mkdir(parents=True,exist_ok=True)
        work=safe(MIG/'work'/v.board/f'{n:03}',ROOT);work.mkdir(parents=True,exist_ok=True)
        env['MAGICK_TEMPORARY_PATH']=str(work); candidate=work/f'candidate-{uuid.uuid4().hex}.avif'
        expected=((row['width'],row['height']),row['rgb8Sha256'])
        mode='direct from verified speed4 AVIF';enc_seconds=0
        # A prior interrupted page with no evidence is left intact in the work directory.
        if out.exists():
            os.replace(out,work/f'interrupted-output-{uuid.uuid4().hex}.avif')
        def encode(inp):
            global dummy
            start=time.perf_counter()
            cmd=[str(MAGICK),'-limit','thread','2',str(inp),'-colorspace','sRGB','-depth','8','-quality','100','-define','heic:chroma=444','-define','heic:cicp=1/13/0/1','-define','heic:speed=8','AVIF:'+str(candidate)]
            res=subprocess.run(cmd,cwd=work,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW)
            if res.returncode:raise RuntimeError(res.stderr[-3000:])
            return time.perf_counter()-start
        try:
            enc_seconds+=encode(src)
            if pixels(candidate)!=expected:
                mode='fallback via exact RGB8 PNG';candidate.unlink()
                with Image.open(src) as im:
                    rgb=im.convert('RGB');assert (rgb.size,hashlib.sha256(rgb.tobytes()).hexdigest())==expected
                    ref=work/f'reference-{uuid.uuid4().hex}.png';rgb.save(ref,format='PNG',compress_level=1)
                try:enc_seconds+=encode(ref)
                finally:ref.unlink(missing_ok=True)
                if pixels(candidate)!=expected:raise RuntimeError(f'Pixel equality failed: {v.board} page {n}')
            q={'page':n,'media':row['media'],'width':row['width'],'height':row['height'],'title':row['title'],'sourceSha256':r['sourceSha256'],'inputSha256':row['sha256'],'inputBytes':row['bytes'],'rgb8Sha256':row['rgb8Sha256'],'sha256':sha(candidate),'bytes':candidate.stat().st_size,'seconds':round(time.perf_counter()-t0,4),'encodeSeconds':round(enc_seconds,4),'decoder':'Pillow '+Image.__version__+' / libavif '+str(features.version('avif')),'encoder':ENCODER,'inputMode':mode}
            if out.exists():raise RuntimeError('Unexpected output collision')
            os.replace(candidate,out);write(proof,q)
            print(f'PAGE {v.board} {n}/{r["pageCount"]} {q["bytes"]} bytes exact RGB8 {q["seconds"]:.2f}s {mode}',flush=True)
        finally:candidate.unlink(missing_ok=True)
if __name__=='__main__':main()
