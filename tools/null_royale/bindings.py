"""Follow the battle configuration into the package's read-only asset catalog."""
from pathlib import Path
import hashlib
import json
import sqlite3
import tomllib
import zipfile


def extract_bindings(root):
    chars = root / 'decoded_text/assets/csv_logic/characters'
    hero = tomllib.loads((chars/'hero_form/musketeer_hero.toml').read_text('utf-8-sig'))
    prefab = hero['EXT']['MusketeerHero']['PrefabAsset']
    with zipfile.ZipFile(root.parents[2]/'user-provided/nulls-royale.apk') as archive:
        catalog = archive.read('assets/assets.scdb')
    db = sqlite3.connect(':memory:')
    db.deserialize(catalog)
    db.execute('PRAGMA query_only=ON')
    db.execute('PRAGMA trusted_schema=OFF')
    output = root/'audit/bindings'
    output.mkdir(exist_ok=True, parents=True)
    rows = {}
    def read(path, kind):
        data, fmt, ty = db.execute(
            'SELECT asset.data,asset.format,meta.assetType FROM asset JOIN meta USING (path) WHERE path=?',
            (path,)).fetchone()
        assert fmt==0 and ty==kind
        dest = output / (Path(path).name+'.json')
        dest.write_bytes(data)
        rows[path] = dict(type=ty,sha256=hashlib.sha256(data).hexdigest(),file=dest.name)
        return json.loads(data)
    def resolve(reference,kind):
        key,uuid = reference.split(' | ')
        ty,filename,actual = db.execute('SELECT assetType,assetFilename,uuid FROM meta WHERE path=?',(key,)).fetchone()
        assert ty==kind and actual==uuid, (key,ty,actual,uuid)
        if kind=='SCW':
            assert filename==key+'.glb' and (root/'raw/assets'/filename).is_file()
            return filename
        return key
    scene=read(prefab,'ScrollRuntimeScene')
    model=next(o for o in scene['data']['children'] if o['name']=='model')
    mesh,action=model['components']
    rig=resolve(mesh['Model'],'SCW')
    machine=resolve(action['AsmAsset'],'AssetASMData')
    states=read(machine,'AssetASMData')['States']
    clips=list(dict.fromkeys(resolve(s['Animation'],'SCW') for s in states if 'Animation' in s))
    attack=next(s for s in states if s['Name']=='Attack')
    marker=next(e['Frame'] for e in attack['Events'] if e.get('Name')=='action_frame')
    walk=next(s for s in states if s['Name']=='Walk')
    flows=dict(db.execute("SELECT assetType,count(*) FROM meta WHERE assetType LIKE 'Logic%Flow%' GROUP BY assetType"))
    other=db.execute("SELECT COUNT(*) FROM meta WHERE assetType LIKE 'Logic%Flow%' AND path NOT LIKE 'logic/autochess/%'").fetchone()[0]
    read('sc3d/vanilla/maps/arn_default/prefab_arn_default','ScrollRuntimeScene')
    read('sc3d/maps/arn_basecamp/prefab_arn_basearena','ScrollRuntimeScene')
    read('sc3d/characters/royalgiant/chr_prefab_royalgiant','ScrollRuntimeScene')
    db.close()
    info=dict(scdb_sha256=hashlib.sha256(catalog).hexdigest(),prefab=prefab,mesh=rig,scale=model['scl'],
              machine=machine,attack_marker=marker,walk_base_speed=walk['BaseSpeed'],animations=clips,
              flow_types=flows,flows_outside_autochess=other,documents=rows)
    (output/'index.json').write_text(json.dumps(info,indent=2),encoding='utf8')
    return info

