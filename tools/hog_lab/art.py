"""Compile directional unit animations from the locally supplied SC assets."""
import csv
import json
import sys
from struct import unpack_from
import re
import tomllib
from concurrent.futures import ProcessPoolExecutor
from PIL import Image
from . import engine as e

sys.path.insert(0,str(e.ROOT/'tools/null_royale'))
from render import Scene as OriginalScene, pixels, render
import cv2
cv2.setNumThreads(1)

OUT=e.OUT/'sprites'
LOGIC=e.ART.parent/'decoded_text/assets/csv_logic'


class Scene(OriginalScene):
    # Small sprites omit attachments and use normal compositing for blend 3/4.
    approximate=True


def definitions():
    units={}
    for base in ('characters','buildings'):
        with (LOGIC/(base+'.csv')).open(encoding='utf-8-sig') as f:
            units.update({r['Name']:r for r in csv.DictReader(f) if r.get('Name')})
        units.update(tomllib.loads((LOGIC/(base+'_evo.toml')).read_text('utf-8-sig')))
    for path in sorted((LOGIC/'characters').rglob('*.toml')):
        obj=tomllib.loads(path.read_text('utf-8-sig').rstrip('\0'))
        for kind in ('CHARACTER','BUILDING','EXT'):
            for k,v in obj.get(kind,{}).items():
                units[k]={**units.get(k,{}),**v}
    def merge(name,seen):
        row=units.get(name,{})
        parent=row.get('Base','').split('.')[-1]
        if not parent or parent in seen:
            return row
        return merge(parent,seen|{name})|row
    return {k:merge(k,set()) for k in units}


def sheets():
    source=definitions()
    names=json.loads(e.worker_battle().unit_types_json())
    bases=json.loads(e.worker_battle().unit_bases_json())
    available={}
    for i,(name,base) in enumerate(zip(names,bases)):
        if re.match(r'Super|.*Chess|GoblinParty|GoblinRocketSilo|TriWizard|BarbarianLauncher|PrinceBuff',name):
            continue
        for k in dict.fromkeys([name,base]):
            row=source.get(k,{})
            src=row.get('FileName') or ''
            prefix=row.get('RedExportName') or row.get('BlueExportName')
            if src.startswith('sc/') and src.endswith('.sc') and prefix:
                scale=row.get('Scale') or 100
                if isinstance(scale,list) and scale[0]=='=':
                    scale=scale[1]
                available[i]=(src[3:-3],prefix,float(scale),k)
                if name in ('HogRider','Cannon','Skeleton','IceSpirits','IceGolemite','Musketeer'):
                    available['blue-'+name]=(src[3:-3],row['BlueExportName'],float(scale),k)
                break
    return names,bases,available


def render_one(job):
    number,(src,prefix,scale)=job
    try:
        sc=Scene(src)
        by_lower={s.lower():s for s in sc.exports}
        frames=[]
        actions={}
        exports={}
        timing={}
        seen={}
        for action,direction in [(a,d) for d in range(9,0,-1) for a in ('run','attack','idle')]:
            paths=[prefix+'_'+action+'1_'+str(direction)]
            if direction==9:
                paths.append(prefix+'_'+action+'1')
                if action=='idle':
                    paths.extend([prefix,prefix+'_1'])
            export=next((by_lower[p.lower()] for p in paths if p.lower() in by_lower),None)
            if export is None:continue
            ids=[]
            obj=sc.clips.get(sc.exports[export])
            offset,n=obj.vec(8) if obj else (0,1)
            # Buildings can store barrel orientations, not a loop, in a single clip.
            turn=export.lower()==prefix.lower() and src.startswith('building') and n==19
            if export.lower()==prefix.lower() and not turn:
                n=1
            info=dict(fps=obj.get(2,'B') or 30 if obj else 30)
            if turn:
                info['turn']=True
            for frame in range(n):
                if obj and sc.strings[unpack_from('<II',obj.d,offset+8*frame)[1]]=='action_frame':
                    info.setdefault('marker',len(ids))
                parts=sc.patches(export,frame)
                if not parts:continue
                # Repeated poses are intentional holds. Store the pixels once,
                # retaining every occurrence on the original frame clock.
                key=tuple((p.shape,p.tile,p.xy.tobytes(),p.color,p.additive) for p in parts)
                if key in seen:
                    ids.append(seen[key])
                    continue
                im,anchor=render(parts,scale/100)
                if not im.getbbox():continue
                seen[key]=len(frames)
                ids.append(len(frames))
                frames.append((im,anchor))
            if ids:
                tag=action+str(direction)
                actions[tag]=ids
                exports[tag]=export
                timing[tag]=info
        if not frames:
            return number,dict(error='no frames',possible=list(sc.exports)[:3])
        x=y=h=0
        rects=[]
        for im,(ax,ay) in frames:
            if x+im.width>2048:
                x,y,h=0,y+h+2,0
            rects.append([x,y,im.width,im.height,round(ax,2),round(ay,2)])
            x+=im.width+2
            h=max(h,im.height)
        sheet=Image.new('RGBA',(max(r[0]+r[2] for r in rects),y+h))
        for (im,_),rect in zip(frames,rects):sheet.paste(im,tuple(rect[:2]))
        sheet.save(OUT/f'{number}.webp',quality=90,method=3)
        return number,dict(rects=rects,actions=actions,exports=exports,source=src,timing=timing)
    except Exception as exc:
        return number,dict(error=str(exc)[:130],source=src)
    finally:
        pixels.cache_clear()


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    names,bases,available=sheets()
    jobs,refs={},{}
    for i,info in available.items():
        key=info[:3]
        refs[i]=jobs.setdefault(key,'sc-'+str(i))
    result=dict(types=names,bases=bases,units={},sheets={})
    errors={}
    with ProcessPoolExecutor(max_workers=3) as pool:
        for idx,row in pool.map(render_one,[(v,k) for k,v in jobs.items()]):
            if 'error' in row:errors[idx]=row
            else:result['sheets'][idx]=row
            if (len(errors)+len(result['sheets']))%20==0:print('rendered',len(result['sheets']),'failed',len(errors),flush=True)
    for i,v in refs.items():
        if v in result['sheets']:
            result['units'][i]=[v,available[i][-1]]
    for i,base in enumerate(bases):
        if i not in result['units'] and base in names and names.index(base) in result['units']:
            result['units'][i]=[result['units'][names.index(base)][0],base]
    # Independently generated skeletal models have their own animation sheets.
    index=e.OUT/'sprites.json'
    if index.exists():
        old=json.loads(index.read_bytes())
        for i,(key,name) in old['units'].items():
            if str(key).startswith('model-') and old['types'][int(i)]==names[int(i)]:
                result['units'][int(i)]=[key,name]
                result['sheets'][key]=old['sheets'][key]
    for name,obj in [('sprites',result),('missing',errors)]:
        temp=e.OUT/(name+'.tmp')
        temp.write_text(json.dumps(obj,separators=(',',':')),encoding='utf8')
        temp.replace(e.OUT/(name+'.json'))
    print('shared sheets',len(result['sheets']),'mapped types',len(result['units']),'bytes',sum(p.stat().st_size for p in OUT.glob('*.webp')))


if __name__=='__main__':
    main()
