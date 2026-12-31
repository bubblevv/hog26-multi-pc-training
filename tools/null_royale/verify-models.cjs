// Validate the file format, then test skinning and per-clip bounds in Three.js.
const fs = require('node:fs')
const path = require('node:path')
const {pathToFileURL} = require('node:url')
const {createRequire} = require('node:module')
const assert = require('node:assert/strict')
const crypto = require('node:crypto')
const dir = path.resolve(__dirname, '../../output/hog_engine/null_royale_1228')
const loader = createRequire(path.join(dir, 'renderer/package.json'))
const validator = loader('gltf-validator')
const sha = b => crypto.createHash('sha256').update(b).digest('hex')
async function run(){
  globalThis.self = globalThis
  // Node checks geometry. Actual image decoding is tested separately in Chrome.
  globalThis.createImageBitmap = async b=>({width:1,height:1,close(){}})
  const {GLTFLoader} = await import(pathToFileURL(loader.resolve('three/addons/loaders/GLTFLoader.js')))
  const T = await import(pathToFileURL(path.join(path.dirname(loader.resolve('three')), 'three.module.js')))
  const unpack = new GLTFLoader()
  const catalog = JSON.parse(fs.readFileSync(path.join(dir,'models/catalog.json')))
  const result = []
  for(const item of catalog){
    const bytes=fs.readFileSync(path.join(dir,'models',item.file))
    assert.equal(sha(bytes), item.sha256)
    for(const [input,hash] of Object.entries(item.inputs)){
      assert.equal(sha(fs.readFileSync(path.join(dir,'raw/assets',input))),hash)
    }
    const validation=await validator.validateBytes(new Uint8Array(bytes))
    assert.equal(validation.issues.numErrors+validation.issues.numWarnings,0,item.file)
    const gltf=await unpack.parseAsync(new Uint8Array(bytes).buffer, '')
    const {scene, animations}=gltf
    assert.deepEqual(animations.map(c=>c.name),item.clips.map(c=>c.name))
    const clips=[]
    const meshes=[]
    scene.traverse(o=>{if(o.isMesh)meshes.push(o)})
    const rounded=v=>v.toArray().map(n=>Math.round(n*10000)/10000)
    for(const clip of animations.length ? animations : [null]){
      const mixer=new T.AnimationMixer(scene)
      if(clip)mixer.clipAction(clip).play()
      const bounds=new T.Box3()
      let previous, motion=0
      for(const alpha of (clip ? [0,.17,.39,.67,.9] : [0])){
        mixer.setTime((clip?.duration||0)*alpha)
        scene.updateMatrixWorld(true)
        const pose=[]
        for(const mesh of meshes) {
          mesh.skeleton?.update()
          const v=new T.Vector3()
          for(let i=0;i<mesh.geometry.attributes.position.count;i++){
            mesh.getVertexPosition(i,v).applyMatrix4(mesh.matrixWorld)
            if(!Number.isFinite(v.lengthSq()))throw Error('Nonfinite vertex '+item.file)
            bounds.expandByPoint(v)
            if(i%13===0)pose.push(v.clone())
          }
        }
        if(previous)pose.forEach((v,i)=>{motion=Math.max(motion,v.distanceTo(previous[i]))})
        previous=pose
      }
      mixer.stopAllAction()
      if(clip)assert(motion>1e-5, item.file+' '+clip.name+' frozen')
      clips.push({name:clip?.name || null, min:rounded(bounds.min),max:rounded(bounds.max),motion:+motion.toFixed(6)})
    }
    console.log(item.file,clips.length,JSON.stringify(clips.find(c=>c.name==='walk')||clips[0]))
    result.push({file:item.file,sha256:item.sha256,issues:validation.issues,clips})
  }
  fs.writeFileSync(path.join(dir,'audit/validation.json'),JSON.stringify(result,null,2))
}
run().catch(e=>{console.error(e);process.exitCode=1})
