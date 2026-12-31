import * as T from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'

const $ = id => document.getElementById(id)
const canvas=$('gl'), catalog=window.assets
const names=['皇家巨人','精英火枪手（LOD0）','火枪手','骷髅兵','精英戈仑冰人','皇家巨人炮弹','长椅','草地','地面','围墙','营地','底座','草坪','精英火枪手（战斗 LOD1）']
const labels={attack:'攻击',attack01:'攻击一',attack02:'攻击二',basic_idle:'待机',idle:'待机',idle_break:'休息',dizzy:'眩晕',walk:'行走',run:'奔跑',victory:'胜利',drop:'部署',spawn:'出现',ability:'技能',skill:'技能',defeated:'退场'}
let renderer, scene, camera, group, mixer, gltf, clip, item, ticket=0, time=0, yaw=-.35, pitch=.14, zoom=1
let active=true, center=new T.Vector3(), worldH=2.1, last=performance.now(), dragging
const cache = new Map()
function fail(e){
  console.error(e)
  $('poster').hidden=false
  $('status').textContent='未能显示 WebGL 画面，可打开预览图或使用 GLB 文件。'+e.message
}
function init(){
  renderer=new T.WebGLRenderer({canvas,alpha:true,antialias:true,preserveDrawingBuffer:true})
  renderer.setClearColor(0,0)
  scene=new T.Scene()
  scene.add(new T.HemisphereLight(0xf6faff,0xffe8d6,1.86))
  for(const [color,strength,x,y,z] of [[0xfff7e6,2.12,3,5,4],[0xd6f1ff,2.45,-3,3,-4],[0xf5feff,.72,-3,1,3]]){
    const l=new T.DirectionalLight(color,strength)
    l.position.set(x,y,z)
    scene.add(l)
  }
  group=new T.Group()
  scene.add(group)
  camera=new T.OrthographicCamera(-1,1,1,-1,.001,5000)
  catalog.forEach((o,i)=>$('select').add(new Option(names[i]+(i>5&&!o.clips.length?' · '+o.file.slice(0,-4):''),i)))
  $('select').onchange=()=>load(+$('select').value).catch(fail)
  $('home').onclick=()=>{yaw=-.35;pitch=.14;zoom=1;draw()}
  $('toggle').onclick=()=>play(!active)
  $('seek').oninput=()=>{play(false);time=(clip?.duration||0)*Math.min(.99999,$('seek').value/1000);draw()}
  canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);dragging=[e.clientX,e.clientY]}
  canvas.onpointermove=e=>{
    if(!dragging)return
    yaw+=(e.clientX-dragging[0])*.012
    pitch=T.MathUtils.clamp(pitch+(e.clientY-dragging[1])*.008,-1.3,1.45)
    dragging=[e.clientX,e.clientY];draw()
  }
  canvas.onlostpointercapture=()=>{dragging=null}
  canvas.onwheel=e=>{e.preventDefault();zoom=T.MathUtils.clamp(zoom*Math.exp(-e.deltaY*.001),.35,4);draw()}
  window.addEventListener('resize',draw)
  window.studio={load,select,draw,play,bake,portrait,get ready(){return !!gltf},get state(){
    return {time,yaw,pitch,active,name:item?.file,clip:clip?.name,clips:gltf?.animations.map(a=>a.name)}
  }}
  const requested=new URLSearchParams(location.search).get('model')
  load(Math.max(0,catalog.findIndex(m=>m.file===requested))).catch(fail)
  requestAnimationFrame(loop)
}
function play(flag){
  active=Boolean(flag&&clip)
  $('toggle').textContent=active?'暂停':'播放'
}
async function load(index){
  const seq=++ticket, info=catalog[index]
  $('status').textContent='加载中…'
  if(!cache.has(index)){
    const raw=Uint8Array.from(atob(info.data),x=>x.charCodeAt(0))
    cache.set(index,new GLTFLoader().parseAsync(raw.buffer,''))
  }
  const obj=await cache.get(index)
  if(seq!==ticket)return
  mixer?.stopAllAction()
  group.clear()
  item=info
  gltf=obj
  group.add(gltf.scene)
  mixer=new T.AnimationMixer(gltf.scene)
  $('select').value=index
  $('title').textContent=names[index]
  $('metrics').innerHTML=[[item.triangles,'三角面'],[item.joints,'关节引用'],[item.clips.length,'动作']].map(([n,k])=>'<div><strong>'+n.toLocaleString()+'</strong>'+k+'</div>').join('')
  $('download').href='models/'+item.file
  $('actions').replaceChildren()
  for(const clip of obj.animations){
    const b=document.createElement('button')
    b.textContent=labels[clip.name]||clip.name
    b.dataset.clip=clip.name
    b.onclick=()=>select(clip.name)
    $('actions').append(b)
  }
  if(!obj.animations.length)$('actions').textContent='静态部件，可拖动旋转'
  yaw=-.35;pitch=index>5&&!obj.animations.length?.46:.14;zoom=1
  select(obj.animations.length?'walk':null)
  $('poster').hidden=true
}
function select(name){
  mixer.stopAllAction()
  clip=gltf.animations.find(c=>c.name===name)
  if(name&&!clip)throw Error('未找到动作 '+name)
  time=0
  if(clip)mixer.clipAction(clip).reset().play()
  play(!!clip)
  $('seek').disabled=$('toggle').disabled=!clip
  for(const b of $('actions').children)b.setAttribute('aria-pressed',b.dataset.clip===name)
  const bounds=item.bounds.find(x=>x.name===name)
  const box=new T.Box3(new T.Vector3(...bounds.min),new T.Vector3(...bounds.max))
  center=box.getCenter(new T.Vector3())
  const sz=box.getSize(new T.Vector3())
  worldH=Math.max(sz.y,Math.hypot(sz.x,sz.z)*.76,sz.x)*1.32
  $('status').textContent=clip ? labels[name]+'　·　'+item.clips.find(c=>c.name===name).frames+' 帧　·　'+clip.duration.toFixed(2)+' 秒' : item.file
  draw()
}
function render(w,h,hWorld,angle,elev,look){
  if(canvas.width!==w||canvas.height!==h)renderer.setSize(w,h,false)
  group.rotation.y=angle
  group.position.copy(look).applyQuaternion(group.quaternion).negate()
  const half=hWorld*.5
  camera.top=half;camera.bottom=-half;camera.right=half*w/h;camera.left=-camera.right
  camera.position.set(0,Math.sin(elev)*1000,Math.cos(elev)*1000)
  camera.lookAt(0,0,0)
  camera.updateProjectionMatrix()
  mixer.setTime(time)
  renderer.render(scene,camera)
}
function draw(){
  if(!gltf)return
  const d=Math.min(1.65,window.devicePixelRatio)
  const w=Math.max(1,Math.round(canvas.clientWidth*d)),h=Math.max(1,Math.round(canvas.clientHeight*d))
  render(w,h,worldH*Math.max(1,h/w)/zoom,yaw,pitch,center)
  $('seek').value=clip?Math.round(time/clip.duration*1000):0
  $('clock').textContent=clip?time.toFixed(2)+' / '+clip.duration.toFixed(2)+' s':'静态'
}
function loop(now){
  if(active&&clip){
    time=(time+Math.min(.1,(now-last)/1000))%clip.duration
    draw()
  }
  last=now
  requestAnimationFrame(loop)
}
// Fixed orthographic camera for sprites of the hero referenced by the battle config.
function bake(angle,fraction){
  play(false)
  time=fraction*clip.duration
  // The deployment clip starts above the normal framing. Keep 60 px per world unit.
  const h=clip.name==='drop'?576:216
  render(216,h,h/60,angle,Math.asin(1542/32/(1068/18)),new T.Vector3(0,0,0))
  return canvas.toDataURL().split(',')[1]
}
// Offline capture uses the same decoded GLB and lights as the interactive viewer.
// Keep each character's framing constant across both actions and all camera angles.
function portrait(height,origin){
  play(false)
  const subject=gltf.scene, animations=gltf.animations
  const animator=new T.AnimationMixer(subject)
  const look=new T.Vector3(0,origin,0)
  const walk=animations.find(c=>c.name==='walk')
  const fire=animations.find(c=>['attack','attack01'].includes(c.name))
  return (angle,elapsed,shoot)=>{
    group.clear()
    group.add(subject)
    mixer=animator
    mixer.stopAllAction()
    mixer.clipAction(shoot?fire:walk).reset().play()
    time=elapsed
    render(512,560,height,angle,.12,look)
    return canvas
  }
}
try{init()}catch(e){fail(e)}
