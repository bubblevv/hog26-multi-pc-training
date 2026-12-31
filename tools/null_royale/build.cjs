const fs=require('node:fs')
const assert=require('node:assert/strict')
const path=require('node:path')
const {createRequire}=require('node:module')
const root=path.resolve(__dirname,'../../output/hog_engine/null_royale_1228')
const modules=path.join(root,'renderer/node_modules')
const dep=createRequire(path.join(root,'renderer/package.json'))
const read=file=>fs.readFileSync(path.join(root,file))
const json=file=>JSON.parse(read(file))
const local=file=>fs.readFileSync(path.join(__dirname,file),'utf8')
const encode=file=>read(file).toString('base64')
function write(name,vars){
  let html=local(name+'.html')
  for(const [k,v] of Object.entries(vars)){
    if(!html.includes('__'+k+'__'))throw Error('No slot for '+k)
    html=html.replace('__'+k+'__',()=>v.replace(/<\/script/gi,'<\\/script'))
  }
  fs.writeFileSync(path.join(root,name+'.html'),html)
  console.log(name, (html.length/1048576).toFixed(2)+' MiB')
}
function models(){
  const bundle=dep('esbuild').buildSync({entryPoints:[path.join(__dirname,'gallery.js')],bundle:true,
    minify:true,write:false,nodePaths:[modules],target:'chrome110',legalComments:'inline'})
  const results=json('audit/validation.json')
  const assets=json('models/catalog.json').map((x,i)=>({...x,bounds:results[i].clips,data:encode('models/'+x.file)}))
  write('models',{ASSETS:JSON.stringify(assets),CODE:bundle.outputFiles[0].text})
  fs.copyFileSync(path.join(modules,'three/LICENSE'),path.join(root,'three-LICENSE.txt'))
}
function battle(){
  const records=json('../hog26_specialist_battle_replay_1228/battle.json')
  const art=json('art2d/index.json'),sheets=json('art2d/motion/index.json')
  sheets.hero=json('art2d/motion/hero.json')
  const hero=json('models/catalog.json').find(x=>x.file==='hero-musketeer-battle.glb')
  assert.equal(sheets.hero.glb,hero.sha256,'Bake the actual battle rig first')
  const binding=json('audit/bindings/index.json')
  assert.equal(sheets.hero.actions['attack01-0'].marker,binding.attack_marker)
  assert(sheets.hero.actions['drop-0'])
  const frames=json('audit/extended.json')
  const images={field:'art2d/arena_training.png'}
  const sprites={}
  for(const name of ['king_red','king_blue','princess_red','princess_blue']){
    sprites[name]=art.sprites[name]
    images[name]='art2d/'+sprites[name].path
  }
  for(const name of Object.keys(sheets)){
    if(['hog','golem'].includes(name)){delete sheets[name];continue}
    images[name]='art2d/motion/'+name+'.webp'
  }
  for(const [name,file] of Object.entries(images)){
    images[name]='data:image/'+(file.endsWith('.webp')?'webp':'png')+';base64,'+encode(file)
  }
  const runs=records.runs
  runs.frontPair={frames:frames.frontPair,plays:runs.single.plays.concat(runs.pair.plays.slice(-1))}
  runs.rearPair={frames:frames.pair,plays:runs.pair.plays}
  for(const k of ['single','back'])runs[k].frames=frames[k]
  const motion=json('audit/motion.json')
  for(const [key,run] of Object.entries(runs)){
    const track=motion[key]
    assert.equal(track.length,run.frames.length)
    for(const [i,f] of run.frames.entries()){
      const row=track[i]
      assert.equal(row.tick,f.tick)
      assert.equal(row.shots.length,f.shots.length)
      // This single-wave archive has at most one projectile per source at a time.
      assert.equal(new Set(row.shots).size,row.shots.length)
      for(const [j,shot] of f.shots.entries()){
        assert(sheets.fx.actions[row.shots[j]])
        assert.equal(shot[0],Number(row.shots[j]==='royal-giant'))
        shot.push(row.shots[j])
      }
      for(const u of f.units){
        u.facing=row.facing[u.id]
        assert.equal(u.facing.length,2)
      }
    }
  }
  const lanes=json('audit/lanes.json')
  assert.equal(Object.keys(lanes).length,24)
  for(const [key,run] of Object.entries(lanes)){
    assert(run.outcome.paired)
    assert.equal(run.outcome.end,run.frames.at(-1).tick)
    for(const f of run.frames){
      assert.equal(new Set(f.shots.map(s=>s[0]+'-'+s[6])).size,f.shots.length)
      for(const [side,x,,,,,src] of f.shots){
        assert(sheets.fx.actions[src])
        if(src==='tower')assert.equal((x<9?1:2),side?3-run.tower:run.tower)
      }
    }
    runs[key]=run
  }
  const data={runs,images,sprites,sheets,board:art.maps.training,engine:records.engine,
    heroScale:binding.scale[0],tickMs:records.tickMs}
  write('battle',{ASSETS:JSON.stringify(data),CODE:local('battle.js')})
}
if(process.argv[2]==='models')models()
else if(process.argv[2]==='battle')battle()
else throw Error('Pass models or battle')

