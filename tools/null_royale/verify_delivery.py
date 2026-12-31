"""Check source attribution, offline views, decoded video and the portable review bundle."""
from pathlib import Path
import hashlib
import json
import sys
import zipfile
import cv2
import numpy as np
if __package__:
    from .review_data import publish_index, publish_sources
else:
    from review_data import publish_index, publish_sources

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'output/hog_engine/null_royale_1228'


def read(file):
    return json.loads((OUT/file).read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_models():
    catalog = read('models/catalog.json')
    checks = read('audit/validation.json')
    assert len(catalog) == 14 and sum(len(m['clips']) for m in catalog) == 44
    audit = read('audit/audit.json')
    native = read('audit/native.json')
    assert native['apk_sha256'] == audit['text']['apk_sha256']
    assert audit['text']['apk_text_verified'] == 600
    matches = set()
    with zipfile.ZipFile(ROOT/'user-provided/nulls-royale.apk') as apk:
        for item, check in zip(catalog, checks, strict=True):
            assert item['file'] == check['file']
            assert item['sha256'] == check['sha256'] == sha((OUT/'models'/item['file']).read_bytes())
            assert not (check['issues']['numErrors'] or check['issues']['numWarnings'])
            for name, digest in item['inputs'].items():
                assert sha(apk.read('assets/'+name)) == digest
                matches.add(name)
        art, layout = read('art2d/index.json'), read('art2d/layout.json')
        groups = [layout['background'], *layout['sprites'].values(), *layout['decorations'].values()]
        assert {p['atlas'] for g in groups for p in g} == set(art['atlases'])
        for name, digest in art['sources'].items():
            assert sha(apk.read('assets/' + name)) == digest, name
            matches.add(name)
        for sheet in read('art2d/motion/index.json').values():
            for name,digest in sheet['sources'].items():
                assert sha(apk.read('assets/sc/'+name)) == digest
                matches.add('sc/'+name)
        assert read('audit/bindings/index.json')['scdb_sha256'] == sha(apk.read('assets/assets.scdb'))
    player = read('audit/player-check.json')
    assert not player['requests'] and not player['errors']
    assert player['laneComparisons'] == 12 and player['aligned']['mismatches'] == 0
    assert player['sync']['hero'] == read('art2d/motion/hero.json')['glb'] == catalog[-1]['sha256']
    assert len(read('audit/gallery-check.json')) == len(catalog)
    weights = 'output/hog_engine/hog26_specialist_warmup_1228/specialist.npz'
    assert sha((ROOT/weights).read_bytes()) == audit['input_sha256'][weights]
    print('PASS', len(matches), 'art inputs, 14 GLBs, 44 clips, unchanged checkpoint,',player['aligned'])


def verify_video(name,fps,count,stills):
    cap = cv2.VideoCapture(str(OUT/(name+'.mp4')))
    assert cap.isOpened() and cap.get(cv2.CAP_PROP_FPS) == fps
    size=(900 if name=='models' else 1000,1600,3)
    previous=None
    motion=0
    comparisons={}
    for i in range(count):
        ok,frame=cap.read()
        assert ok and frame.shape==size,(name,i)
        sample=cv2.resize(frame,(200,110),interpolation=cv2.INTER_NEAREST)
        assert sample.std()>30,(name,i)
        if previous is not None and cv2.absdiff(previous,sample).max()>48:
            motion+=1
        previous=sample
        if name=='models':
            for j in range(3):
                view=frame[140:640,28+520*j:532+520*j]
                # The subject must neither vanish nor strike either vertical crop edge.
                mask=cv2.inRange(view,(200,180,150),(255,255,255))
                assert (mask==0).sum()>1200,(i,j)
                assert np.all(mask[:,[0,-1]]),(i,j,'clipped')
        if i in stills:
            raw=(OUT/(stills[i]+'.jpg')).read_bytes()
            target=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
            assert target is not None and target.shape==size,stills[i]
            err=cv2.absdiff(frame,target).mean()
            assert err<6,(name,i,err)
            comparisons[stills[i]]=round(float(err),3)
    assert not cap.read()[0]
    cap.release()
    assert motion>count*.5,(name,motion,count)
    print('PASS',name,count,'frames,',motion,'changing, reference MAE',comparisons)
    return dict(frames=count,seconds=count/fps,fps=fps,changes=motion,reference_mae=comparisons)


def package():
    publish_index()
    items = ['index.html','battle.html','models.html','three-LICENSE.txt','models/catalog.json',
             'preview.jpg','impact.jpg','in-flight.jpg','cannon-end.jpg','lanes.jpg',
             'model-preview.jpg','models.jpg','variants.jpg','defense.mp4','models.mp4',
             'cannon.mp4','lanes.mp4','audit/audit.json','audit/validation.json',
             'audit/gallery-check.json','audit/player-check.json','audit/lane-results.json',
             'audit/native.json','audit/videos.json','audit/video-check.json','audit/bindings/index.json']
    items += publish_sources()
    items += ['models/'+m['file'] for m in read('models/catalog.json')]
    items += ['audit/bindings/'+v['file'] for v in read('audit/bindings/index.json')['documents'].values()]
    items += ['art2d/'+s['path'] for s in read('art2d/index.json')['sprites'].values()]
    items += ['art2d/index.json','art2d/layout.json','art2d/arena_training.png','art2d/arena_training_board.png','art2d/preview.png']
    items += ['art2d/'+a['path'] for a in read('art2d/index.json')['atlases'].values()]
    items += ['art2d/motion/'+f.name for f in sorted((OUT/'art2d/motion').iterdir())
              if f.suffix in ('.json','.webp')]
    doc=Path(__file__).with_name('REVIEW.md').read_bytes()
    (OUT/'REVIEW.md').write_bytes(doc)
    items.append('REVIEW.md')
    assert len(items)==len(set(items))
    manifest={k:sha((OUT/k).read_bytes()) for k in items}
    (OUT/'SHA256SUMS.txt').write_text(''.join(f'{v}  {k}\n' for k,v in manifest.items()),encoding='utf8')
    dest=OUT/'null-royale-review.zip'
    with zipfile.ZipFile(dest.with_suffix('.partial'), 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for k in items+['SHA256SUMS.txt']:
            z.write(OUT/k,k)
    with zipfile.ZipFile(dest.with_suffix('.partial')) as z:
        assert all(sha(z.read(k))==digest for k,digest in manifest.items())
        assert z.read('SHA256SUMS.txt')==(OUT/'SHA256SUMS.txt').read_bytes()
    dest.with_suffix('.partial').replace(dest)
    print('PASS',dest.name,len(items)+1,'members,',dest.stat().st_size,'bytes')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Verification requires assertions')
    check_models()
    # 17.25 s before the paired chapter, 265 normal frames, then six frames per tick.
    checks = {
        'defense':verify_video('defense',20,735,{125:'preview',664:'in-flight',670:'impact'}),
        'lanes':verify_video('lanes',20,458,{270:'lanes'}),
        'cannon':verify_video('cannon',20,595,{530:'cannon-end'}),
        'models':verify_video('models',24,384,{1:'models',193:'variants'}),
    }
    (OUT/'audit/video-check.json').write_text(json.dumps(checks,indent=2),encoding='utf8')
    if '--package' in sys.argv:
        package()
