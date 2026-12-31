// One headless context for the shared hero sheets. No recorded battle frames.
const {chromium}=require('playwright')
const path=require('node:path'),fs=require('node:fs')
const renderer=path.resolve(__dirname,'../../output/hog_engine/null_royale_1228/renderer')
const esbuild=require(path.join(renderer,'node_modules/esbuild'))
const tmp=process.argv[2]

async function render(job){
  const T=window.THREE
  const raw=Uint8Array.from(atob(job.glb),ch=>ch.charCodeAt(0))
  const gltf=await new window.Loader().parseAsync(raw.buffer,'')
  const root=gltf.scene,scene=new T.Scene()
  scene.add(root,new T.HemisphereLight(0xf6faff,0xffe8d6,1.9))
  for(const [c,p,x,y,z] of [[0xfff7e6,2.1,3,5,4],[0xd6f1ff,2.45,-3,3,-4],[0xf5feff,.72,-3,1,3]]){
    const light=new T.DirectionalLight(c,p)
    light.position.set(x,y,z)
    scene.add(light)
  }
  const mixer=new T.AnimationMixer(root),camera=new T.OrthographicCamera()
  const view=window.view
  const clips=gltf.animations.length?gltf.animations:[null]
  const angle=Math.asin(1542/32/(1068/18))
  const samples=[]
  let reach=0
  function pose(clip,t,yaw){
    mixer.stopAllAction()
    root.rotation.y=yaw
    if(clip){
      mixer.clipAction(clip).reset().play()
      mixer.setTime(clip.duration*t)
    }
    root.updateMatrixWorld(true)
  }
  for(const clip of clips){
    const count=clip?job.timing[clip.name].frames:1
    for(let dir=1;dir<=9;dir++){
      const yaw=(9-dir)*Math.PI/8
      for(let i=0;i<count;i++){
        const f=i/count
        pose(clip,f,yaw)
        // Skinned meshes need fresh joint matrices for animated bounds.
        root.traverse(o=>{if(o.isSkinnedMesh)o.skeleton.update()})
        const b=new T.Box3().setFromObject(root,true)
        const max=Math.max(b.min.length(),b.max.length(),b.getSize(new T.Vector3()).length())
        if(!Number.isFinite(max)||max<=0)throw Error('Unusable geometry '+job.name)
        reach=Math.max(reach,max)
        samples.push({clip,f,yaw,file:job.name+'-'+(clip?.name||'idle')+dir+'-'+String(i).padStart(4,'0')+'.png'})
      }
    }
  }
  const half=reach*1.025
  camera.left=camera.bottom=-half
  camera.right=camera.top=half
  camera.near=.001
  camera.far=half*20
  camera.position.set(0,Math.sin(angle)*half*5,Math.cos(angle)*half*5)
  camera.lookAt(0,0,0)
  camera.updateProjectionMatrix()
  const images={}
  for(const {clip,f,yaw,file} of samples){
    pose(clip,f,yaw)
    view.render(scene,camera)
    images[file]=view.domElement.toDataURL().split(',')[1]
  }
  root.traverse(o=>{
    if(o.isMesh){
      o.geometry.dispose()
      for(const m of [o.material].flat()){m.map?.dispose();m.dispose()}
    }
  })
  return images
}

async function main(){
  const js=esbuild.buildSync({bundle:true,write:false,minify:true,stdin:{resolveDir:renderer,
    contents:"import * as T from 'three';import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';"+
      "window.THREE=T;window.Loader=GLTFLoader;window.view=new T.WebGLRenderer({alpha:true,antialias:true,preserveDrawingBuffer:true});window.view.setSize(384,384,false);"}})
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--enable-unsafe-swiftshader']})
  try{
    const page=await browser.newPage()
    await page.addScriptTag({content:js.outputFiles[0].text})
    for(const job of JSON.parse(fs.readFileSync(path.join(tmp,'jobs.json')))){
      const glb=fs.readFileSync(path.join(tmp,job.name+'.glb')).toString('base64')
      const images=await page.evaluate(render,{...job,glb})
      for(const [file,bytes] of Object.entries(images))fs.writeFileSync(path.join(tmp,file),Buffer.from(bytes,'base64'))
      console.log(job.name,Object.keys(images).length)
    }
  }finally{await browser.close()}
}
main().catch(err=>{console.error(err);process.exitCode=1})
