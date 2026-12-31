// Bake the supplied battle LOD1 and its real firing marker for both halves of the arena.
const {chromium}=require('playwright')
const path=require('node:path'),fs=require('node:fs')
const {createHash}=require('node:crypto')
const assert=require('node:assert/strict')
const root=path.resolve(__dirname,'../../output/hog_engine/null_royale_1228')
const renderer=path.join(root,'renderer')
const esbuild=require(path.join(renderer,'node_modules/esbuild'))
const read=file=>JSON.parse(fs.readFileSync(path.join(root,file)))

async function bake({data,hero,binding}){
  const T=window.THREE
  const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0))
  const model=await new window.Loader().parseAsync(bytes.buffer,'')
  const mixer=new T.AnimationMixer(model.scene),body=new T.Group()
  const muzzle=model.scene.getObjectByName('Weapon2_R')
  body.add(model.scene)
  const scene=new T.Scene()
  scene.add(body,new T.HemisphereLight(0xf6faff,0xffe8d6,1.86))
  for(const [color,power,x,y,z] of [[0xfff7e6,2.12,3,5,4],[0xd6f1ff,2.45,-3,3,-4],[0xf5feff,.72,-3,1,3]]){
    const light=new T.DirectionalLight(color,power)
    light.position.set(x,y,z)
    scene.add(light)
  }
  // Match tools/null_royale/gallery.js: 60 pixels per world unit, feet at the origin.
  const view=new T.WebGLRenderer({alpha:true,antialias:true,preserveDrawingBuffer:true})
  const camera=new T.OrthographicCamera(-1,1,1,-1,.001,5000)
  const angle=Math.asin(1542/32/(1068/18))
  camera.position.set(0,Math.sin(angle)*1000,Math.cos(angle)*1000)
  camera.lookAt(0,0,0)
  const scratch=document.createElement('canvas'),sheet=document.createElement('canvas')
  sheet.width=2048
  sheet.height=4096
  const ctx=scratch.getContext('2d',{willReadFrequently:true})
  const dest=sheet.getContext('2d',{willReadFrequently:true})
  const actions={},rects=[]
  let left=0,top=0,row=0
  function pack(w,h){
    ctx.clearRect(0,0,w,h)
    ctx.drawImage(view.domElement,0,0)
    const pixels=ctx.getImageData(0,0,w,h).data
    let x0=w,x1=0,y0=h,y1=0
    for(let y=0;y<h;y++)for(let x=0;x<w;x++)if(pixels[(y*w+x)*4+3]){
      x0=Math.min(x0,x);x1=Math.max(x1,x+1)
      y0=Math.min(y0,y);y1=Math.max(y1,y+1)
    }
    if(!x1||!x0||!y0||x1===w||y1===h)throw Error('Empty or clipped sprite '+rects.length)
    const width=x1-x0,height=y1-y0
    if(left+width>sheet.width){top+=row+3;left=row=0}
    if(top+height>sheet.height)throw Error('Hero sheet too large')
    dest.drawImage(scratch,x0,y0,width,height,left,top,width,height)
    rects.push([left,top,width,height,w/2-x0,h/2-y0])
    left+=width+3
    row=Math.max(row,height)
    return rects.length-1
  }
  for(const name of ['walk','attack01','idle','drop']){
    const clip=model.animations.find(a=>a.name===name)
    const {frames,seconds}=hero.clips.find(a=>a.name===name)
    // Each looping track repeats its first sample at the end.
    const n=frames-1,step=name==='walk'?binding.walk_base_speed:1
    const w=216,h=name==='drop'?576:216
    view.setSize(w,h,false)
    scratch.width=w;scratch.height=h
    camera.top=h/120;camera.bottom=-camera.top
    camera.right=w/120;camera.left=-camera.right
    camera.updateProjectionMatrix()
    mixer.stopAllAction()
    mixer.clipAction(clip).reset().play()
    for(let degree=0;degree<=(name==='drop'?0:180);degree+=20){
      const action=actions[name+'-'+degree]={ids:[],fps:n*step/seconds}
      body.rotation.y=Math.PI+degree*Math.PI/180
      for(let i=0;i<n;i++){
        mixer.setTime(clip.duration*i/n)
        view.render(scene,camera)
        action.ids.push(pack(w,h))
        if(name==='attack01'&&i===binding.attack_marker){
          action.marker=i
          const p=muzzle.getWorldPosition(new T.Vector3()).project(camera)
          action.muzzle=[p.x*w/2,-p.y*h/2].map(v=>+v.toFixed(2))
        }
      }
    }
  }
  view.dispose()
  scratch.width=sheet.width
  scratch.height=top+row
  ctx.drawImage(sheet,0,0)
  const url=scratch.toDataURL('image/webp',.95)
  if(!url.startsWith('data:image/webp;'))throw Error('WebP encoder unavailable')
  return {pixels:url.split(',')[1],meta:{actions,rects,glb:hero.sha256},size:[scratch.width,scratch.height]}
}

async function main(){
  const hero=read('models/catalog.json').find(m=>m.file==='hero-musketeer-battle.glb')
  const binding=read('audit/bindings/index.json')
  const glb=fs.readFileSync(path.join(root,'models',hero.file))
  assert.equal(createHash('sha256').update(glb).digest('hex'),hero.sha256)
  assert.equal(hero.prefab,binding.prefab)
  const js=esbuild.buildSync({bundle:true,write:false,minify:true,stdin:{resolveDir:renderer,
    contents:"import * as T from 'three';import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';"+
      "window.THREE=T;window.Loader=GLTFLoader;"}})
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--enable-unsafe-swiftshader']})
  try{
    const page=await browser.newPage()
    await page.addScriptTag({content:js.outputFiles[0].text})
    const {meta,pixels,size}=await page.evaluate(bake,{data:glb.toString('base64'),hero,binding})
    for(let angle=0;angle<=180;angle+=20){
      const shot=meta.actions['attack01-'+angle]
      assert.equal(shot.marker,binding.attack_marker)
      assert(shot.muzzle.every(Number.isFinite))
    }
    const out=path.join(root,'art2d/motion/hero-full')
    fs.writeFileSync(out+'.webp',Buffer.from(pixels,'base64'))
    fs.writeFileSync(out+'.json',JSON.stringify(meta))
    console.log('Blue musketeer',size,meta.rects.length,'frames')
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
