"""Build small reusable sheets for hero units from the supplied Android package."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json
import sqlite3
import subprocess

from PIL import Image
from . import art
from . import engine as e
from sc5 import APK
from convert import Writer, RED
from odin import Odin


# Simulator unit, asset folder, mesh, clip stem, idle/walk/attack suffixes,
# display height in the half-size sprite sheet. Only use matching skeletons.
MODELS = (
    ('SkeletonTrooper','balloon','skydiver_lod1','skydiver','idle walk attack',46),
    ('MusketeerTurret','musketeer','turret_lod1','','',53),
    ('GoblinHero_Flag_Building','goblins','totem','totem','idle',62),
    ('EliteArcherHero_Dummy','magic_archer','decoy','','decoyidle',61),
    ('TombstoneHero_Monster_Active','tombstone','skeletonqueen_lod1','skeletonqueen','basicidle walk attack',73),
    ('DarkPrinceHero_Mount','darkprince','rhino_lod1','rhino','idle walk sep_attack',60),
    ('TombstoneHero','tombstone','lod1','','',84),
    ('MusketeerHero','musketeer','lod0','','idle walk attack01',74),
    ('IceGolemiteHero','icegolem','lod0','','basic_idle walk attack01',65),
    ('GiantHero','giant','lod0','','basic_idle walk attack01',94),
    ('MiniPekkaHero','minipekka','lod0','','idle walk attack',60),
    ('GoblinHero','goblins','lod1','lowpoly','basic_idle walk attack01',45),
    ('EliteArcherHero','magic_archer','lod0','','basicidle walk attack',67),
    ('BalloonHero','balloon','lod0','','idle walk attack',106),
    ('WizardHero','wizard','lod0','','basic_idle walk attack',74),
    ('WizardHero_air','wizard','lod0','','idle_flying walk_flying attack_flying',74),
    ('KnightHero','knight','lod0','','idle walk attack1',67),
    ('BowlerHero','bowler','lod0','','basicidle walk01 normalattack',82),
    ('BarbLogBarbarianHero','barbarian_barrel','lod0','withbarreloff','idle walk attack',60),
)


def animation_settings(archive):
    """Match the exact animation asset, since variants can have different markers."""
    db=sqlite3.connect(':memory:')
    settings={}
    try:
        db.deserialize(archive.read('assets/assets.scdb'))
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        for (raw,) in db.execute("""SELECT asset.data FROM asset JOIN meta USING(path)
                WHERE assetType='AssetASMData' AND path LIKE 'sc3d/characters/hero/%'
                AND path NOT LIKE '%collection%' ORDER BY path"""):
            for state in json.loads(raw)['States']:
                if 'Animation' not in state:
                    continue
                path=state['Animation'].split(' | ')[0]+'.glb'
                info=settings.setdefault(path,dict(speed=state.get('BaseSpeed',1)))
                for event in state.get('Events',[]):
                    if event.get('Name')=='action_frame':
                        info['marker']=event['Frame']
    finally:
        db.close()
    return settings


def geometry(archive, root, entry, settings):
    name,folder,model,stem,clips,height=entry
    prefix='assets/sc3d/characters/hero/hero_'+folder+'/'
    library={Path(p).stem:p for p in archive.namelist() if p.startswith(prefix) and p.endswith('.glb')}
    base='hero_'+folder.replace('_','')
    def extract(key):
        if not key.startswith('assets/sc3d/') or '..' in Path(key).parts:
            raise ValueError(key)
        dest=root/key[7:]
        dest.parent.mkdir(exist_ok=True,parents=True)
        dest.write_bytes(archive.read(key))
        return dest
    rig=next(p for k,p in library.items() if k.endswith('_'+model+'_rig'))
    source=extract(rig)
    for material in Odin(source).metadata['materials']:
        for key,path in material['variables']['textures'].items():
            if key in ('diffuseTex','teamColorTex'):
                extract('assets/'+path.split('#')[0])
    writer=Writer(root,source,RED)
    # Some clips have extra scale compensation controls or rename a root.
    # Project only actual joints onto the same full hierarchy in the model.
    def normalized(path):
        return tuple('root' if p=='root_s' else p.lower() for p in path if not p.endswith(':SSC'))
    targets={normalized(k):v for k,v in writer.targets.items()}
    used,timing={},{}
    for action,suffix in zip(('idle','run','attack'),clips.split()):
        k='_'.join(filter(None,[base,stem,suffix]))
        clip=extract(library.get(k) or library['chr_'+k])
        anim=Odin(clip)
        # Some LODs omit leaf controls for attachments. Never drop a parent of a bound joint.
        for i in range(len(anim.nodes)):
            path=anim.key(i)
            if not path[-1].endswith(':SSC') and normalized(path) in targets:
                writer.targets[path]=targets[normalized(path)]
                continue
            if path not in writer.targets and not any(t[:len(path)]==path for t in writer.targets):
                writer.omitted.add(path)
        track=writer.clip(clip,action)
        config=settings.get(clip.relative_to(root).as_posix(),{})
        frames=max(1,track['frames']-1)
        timing[action]=dict(frames=frames, fps=frames*config.get('speed',1)/(track['seconds'] or 1))
        if 'marker' in config:
            timing[action]['marker']=config['marker']
        used[action]=clip.stem
    writer.write(root/(name+'.glb'))
    return dict(name=name,height=height,clips=used,timing=timing,mesh=rig[7:],omitted=len(writer.omitted))


def collect(root,job):
    """Use one scale and origin across every angle and frame of a unit."""
    name=job['name']
    frames=[]
    actions={}
    for f in sorted(root.glob(name+'-*.png')):
        with Image.open(f) as im:
            bounds=im.getbbox()
            if not bounds or min(bounds)<1 or bounds[2]>=im.width or bounds[3]>=im.height:
                raise ValueError(('empty or clipped',f.name,bounds))
            action=f.stem.split('-')[1]
            actions.setdefault(action,[]).append(len(frames))
            frames.append((im.crop(bounds),im.width/2-bounds[0],im.height/2-bounds[1]))
    if not frames:
        raise ValueError('no images for '+name)
    scale=job['height']/frames[actions['idle9'][0]][0].height
    sprites=[]
    boxes=[]
    x=y=h=0
    for frame,ax,ay in frames:
        w,hf=round(frame.width*scale),round(frame.height*scale)
        if x+w>2048:
            y+=h+2
            x=h=0
        sprites.append(frame.resize((w,hf),Image.Resampling.LANCZOS))
        boxes.append([x,y,w,hf,round(ax*scale,2),round(ay*scale,2)])
        h=max(h,hf)
        x+=w+2
    sheet=Image.new('RGBA',(max(b[0]+b[2] for b in boxes),y+h))
    for sprite,box in zip(sprites,boxes):
        sheet.paste(sprite,tuple(box[:2]))
    tag='model-full-'+name
    sheet.save(art.OUT/(tag+'.webp'),quality=90,method=3)
    timing={k:job['timing'].get(k[:-1],dict(fps=30,frames=1)) for k in actions}
    for key,seq in actions.items():
        info=timing[key]
        if len(seq)!=info['frames'] or not 0<=info.get('marker',0)<len(seq):
            raise ValueError((name,key,len(seq),info))
    return tag,dict(actions=actions,timing=timing,rects=boxes,source=job['mesh'],clips=job['clips'],
                    omitted=job['omitted'])


def main():
    index=e.OUT/'sprites.json'
    data=json.loads(index.read_bytes())
    with TemporaryDirectory(prefix='hog26-art-') as temp, ZipFile(APK) as archive:
        root=Path(temp)
        jobs=[]
        settings=animation_settings(archive)
        for entry in MODELS:
            job=geometry(archive,root,entry,settings)
            print(entry[0],job['timing'],flush=True)
            jobs.append(job)
        (root/'jobs.json').write_text(json.dumps(jobs),encoding='utf8')
        subprocess.run(['node',str(Path(__file__).with_name('hero-sheet.cjs')),temp],check=True)
        for job in jobs:
            tag,meta=collect(root,job)
            data['sheets'][tag]=meta
            name=job['name']
            data['units'][str(data['types'].index(name))]=[tag,name]
            if name=='TombstoneHero_Monster_Active':
                passive='TombstoneHero_Monster_Passive'
                data['units'][str(data['types'].index(passive))]=[tag,name]
    used={s for s,_ in data['units'].values()}
    data['sheets']={k:v for k,v in data['sheets'].items() if k in used}
    tmp=index.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,separators=(',',':')),encoding='utf8')
    tmp.replace(index)
    print(len(jobs),'model sheets ready')


if __name__=='__main__':
    main()
