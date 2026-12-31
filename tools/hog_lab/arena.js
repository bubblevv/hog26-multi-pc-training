// Draw engine samples directly. Motion sheets are shared by every match.
const clamp=(v,min,max)=>Math.min(max,Math.max(min,v))
const color=side=>side?'#ff7075':'#59b6ff'
const lerp=(a,b,p)=>a+(b-a)*p
const angle=(dx,dy)=>Math.atan2(Math.abs(dx),dy)*180/Math.PI
export const icon=(key,form='base')=>'/card/'+key+(form==='base'?'':'-'+form)+'.webp'

export function downloadMatch(match,stem){
  const a=document.createElement('a')
  a.download=stem+'.json'
  a.href=URL.createObjectURL(new Blob([JSON.stringify(match)],{type:'application/json'}))
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}

// A tab can still be served by a pre-library process until its next restart.
export function matchNavigation(info,source,request){
  const link=document.querySelector('a[href="/matches"]')
  if(!info.matches){
    if(link)link.href='http://127.0.0.1:8773/matches'
    return
  }
  if(!source)return
  const save=document.getElementById('saveMatch')
  save.hidden=save.disabled=false
  save.onclick=async()=>{
    if(document.body.dataset.ready!=='true')return
    save.disabled=true;save.textContent='核验中…'
    try{
      const selection=request()
      const reply=await fetch('/matches/export',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({source,selection})})
      const result=await reply.json()
      if(!reply.ok)throw Error(result.error||'回放导出失败')
      downloadMatch(result,source+'-'+result.seed+'-'+(selection.variant||selection.method))
    }catch(error){
      const hint=document.getElementById('notice')
      hint.textContent=error.message;hint.hidden=false
      setTimeout(()=>{if(hint.textContent===error.message)hint.hidden=true},5000)
    }finally{save.disabled=false;save.textContent='保存对局'}
  }
}

export async function transferMatch(input,path){
  const res=await fetch(path==='/matches'?'/matches/play':'/replay',{
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(path==='/matches'?{match:input}:input)})
  if(!res.ok)throw Error((await res.json().catch(()=>({}))).error||'导入失败')
  // One-use handoff between the two existing viewers in this tab.
  sessionStorage.setItem('hog26:transfer',JSON.stringify(input))
  location.assign(path+'?import=1')
}

export function takeMatch(){
  if(!new URLSearchParams(location.search).has('import'))return
  const raw=sessionStorage.getItem('hog26:transfer')
  sessionStorage.removeItem('hog26:transfer')
  return raw&&JSON.parse(raw)
}

// The engine reports 1 throughout aiming AND cooldown, and 2 on the strike tick.
// Only the latter (or a tower launch) may advance a clip across its action marker.
function strikeFrame(times,clip,t,rate=clip.fps/20){
  if(!times?.length)return null
  const n=clip.ids.length,marker=clip.marker??Math.floor(n/2)
  const next=times.findIndex(at=>at>t)
  const before=next===0?-Infinity:times[next===-1?times.length-1:next-1]
  const after=next===-1?Infinity:times[next]
  // A fast attack can begin its next wind-up before recovery has finished.
  if((after-before)*rate<n)return Math.floor(marker+(t-before)*n/(after-before))%n
  const index=Math.floor(marker+(t-before)*rate)
  if(index>=0&&index<n)return index
  const windup=Math.floor(marker+(t-after)*rate)
  return windup>=0&&windup<n?windup:null
}

function unitClips(meta){
  const clips={}
  for(const [name,value] of Object.entries(meta.actions)){
    if(!Array.isArray(value)){clips[name]=value;continue}
    const info=meta.timing?.[name]
    // Older model sheets store sparse poses rather than source frame times.
    clips[name]={ids:value,fps:value.length/(name.startsWith('run') ? .65 : .8),...info}
  }
  return clips
}

function directional(clips,action,dir){
  if(clips[action+dir])return clips[action+dir]
  // Sparse sheets have only front, side and back views.
  for(let i=1;i<9;i++){
    const clip=clips[action+(dir-i)]||clips[action+(dir+i)]
    if(clip)return clip
  }
}

// Leave connections free for playback while the card list is being browsed.
const pendingIcons=new Set()
let loadingIcons=0
function loadIcons(){
  while(loadingIcons<2&&pendingIcons.size){
    const img=pendingIcons.values().next().value
    pendingIcons.delete(img)
    if(!img.isConnected||img.src)continue
    visibleIcons.unobserve(img)
    loadingIcons++
    img.onload=img.onerror=()=>{
      img.onload=img.onerror=null
      loadingIcons--
      loadIcons()
    }
    img.src=img.dataset.src
  }
}
const visibleIcons=new IntersectionObserver(entries=>{
  for(const {target,isIntersecting} of entries){
    if(isIntersecting)pendingIcons.add(target)
    else pendingIcons.delete(target)
  }
  loadIcons()
})
export function watchIcons(list){
  visibleIcons.disconnect()
  pendingIcons.clear()
  list.querySelectorAll('img[data-src]').forEach(img=>visibleIcons.observe(img))
}

export class Arena{
  constructor(canvas,data){
    this.canvas=canvas
    this.c=canvas.getContext('2d',{alpha:false})
    this.data=data
    this.art=data.art
    this.keys=Object.fromEntries(Object.entries(data.cards).map(([key,c])=>[c.id,key]))
    const {arena}=this.art
    this.x=x=>arena.board_xywh[0]+x*arena.tile_px[0]
    this.y=y=>arena.board_xywh[1]+(32-y)*arena.tile_px[1]
    this.grid=false
    this.zoom=false
    this.mark=null
    this.images=new Map()
  }

  async load(run){
    const files=new Set(['/arena.png','/motion/archer.webp','/motion/fx.webp'])
    if(this.art.hud)files.add('/hud.png')
    for(const name of Object.keys(this.art.towers))files.add('/tower/'+name+'.png')
    const {key,form}=run.record
    const fileFor=card=>icon(card,card===key?form:'base')
    const units=new Map(), shots=new Map(), launches=new Map()
    const animations=[]
    let previous=new Map()
    const missing=new Set(),shared=new Set()
    const {types}=this.art.units
    const native=run.full?.engine==='native'
    const skeleton=types.indexOf('Skeleton')
    for(const [t,f] of run.frames.entries()){
      const states=new Map()
      for(const u of f.units){
        // Native 15.535.13 reports the spawning card on both the building
        // (250 max HP) and its skeletons (38). Only change the display type.
        if(native&&skeleton>=0&&this.keys[u[3]]==='tombstone'&&u[7]===38)u[2]=skeleton
        const uid=u[0],old=previous.get(uid)
        const prior=old?.[2]===u[2]?animations[t-1].get(uid):null
        const moving=prior&&Math.hypot(old[4]-u[4],old[5]-u[5])>.003
        // Slow walkers can stand on the same simulation coordinate for two ticks.
        const stride=moving||prior?.action==='run'&&prior.still<2
        const aiming=u[11]||prior?.action==='attack'&&run.frames[t+1]?.units.some(v=>v[0]===uid&&v[11])
        const action=u[8]?'drop':aiming?'attack':stride?'run':'idle'
        const age=prior?.action===action?prior.age+1:0
        const flip=Math.abs(u[9])<Math.abs(u[10])*.19?(prior?.flip??false):u[9]<0
        states.set(uid,{action,age,flip,still:moving?0:(prior?.still??0)+1})
        if(u[11]===2){
          if(!launches.has(uid))launches.set(uid,[])
          launches.get(uid).push(t)
        }
      }
      animations.push(states)
      previous=new Map()
      for(const u of f.units){
        const [uid,side,type,source]=u
        previous.set(uid,u)
        const tag=type+'-'+side
        if(units.has(tag))continue
        const name=types[type]
        const special={RoyalGiant:'rg',Cannon:!side&&'cannon',MusketeerHero:!side&&'hero',Skeleton:'skeleton',IceSpirits:'ice'}[name]
        const art=this.art.units
        const match=art.units[side?type:'blue-'+name]||art.units[type]
        let file,meta
        if(special){
          file=special==='hero'&&this.art.heroFile||'/motion/'+special+'.webp'
          meta=this.art.motion[special]
        }else if(match){
          file='/unit/'+match[0]+'.webp';meta=art.sheets[match[0]]
          if(name!==match[1])shared.add(name)
        }else{
          file=fileFor(this.keys[source]||key)
          missing.add(name)
        }
        files.add(file)
        units.set(tag,{file,meta,special,clips:meta&&unitClips(meta)})
      }
      for(const p of f.shots){
        const id=p[0]+'-'+p[6]
        if(!shots.has(id)){
          shots.set(id,t)
          const source=p[7]
          // Towers have no unit row. A volley still represents one shot.
          if(source>=0&&source<6){
            if(!launches.has(source))launches.set(source,[])
            if(launches.get(source).at(-1)!==t)launches.get(source).push(t)
          }
        }
      }
      for(const spell of f.spells)files.add(fileFor(this.keys[spell[1]]||key))
    }
    const loaded=new Map(), queue=[...files]
    // Full battles load both rosters. Leave room for navigation and /matches/status.
    await Promise.all(Array.from({length:3},async()=>{
      while(queue.length){
        const file=queue.shift()
        let im=this.images.get(file)
        if(!im){
          for(let attempt=0;attempt<3;attempt++){
            im=new Image()
            im.src=file
            try{await im.decode();break}catch{
              if(attempt===2)throw new Error('无法加载素材 '+file)
              await new Promise(resolve=>setTimeout(resolve,150*(attempt+1)))
            }
          }
        }
        loaded.set(file,im)
      }
    }))
    return {run,units,shots,animations,launches,loaded,missing,shared,fileFor}
  }

  attach(state){
    Object.assign(this,state)
    this.images=state.loaded
    this.mark=null
  }

  box(){
    // Magnify the active lane while retaining the same world coordinates.
    if(!this.zoom)return [0,0,1440,1920]
    return [this.run.record.lane===14?600:0,685,840,1120]
  }
  visible([x,y]){
    const [left,top,w,h]=this.box()
    const cx=this.x(x+.5),cy=this.y(y+.5)
    return cx>=left+40&&cx<=left+w-40&&cy>=top+40&&cy<=top+h-40
  }
  cell(event){
    const r=this.canvas.getBoundingClientRect()
    const [x,y,w,h]=this.box()
    const fit=Math.min(r.width/w,r.height/h)
    const u=x+(event.clientX-r.left-(r.width-w*fit)/2)/fit
    const v=y+(event.clientY-r.top-(r.height-h*fit)/2)/fit
    const a=Math.floor((u-this.x(0))/(this.x(1)-this.x(0)))
    const b=Math.floor((this.y(0)-v)/(this.y(0)-this.y(1)))
    return a>=0&&a<18&&b>=0&&b<32?[a,b]:null
  }

  rect(x,y,w,h,r,fill){
    if(w<=0||h<=0)return
    const c=this.c
    c.fillStyle=fill;c.beginPath();c.roundRect(x,y,w,h,r);c.fill()
  }
  text(s,x,y,size,fill='#fff',align='center'){
    const c=this.c
    c.font='bold '+size+'px "Microsoft YaHei UI",sans-serif'
    c.fillStyle=fill;c.textAlign=align;c.textBaseline='middle';c.fillText(s,x,y)
  }
  number(value,x,y,size){
    const atlas=this.images.get('/hud.png')
    const glyphs=[...String(value)].map(n=>this.art.hud.rects[n])
    const scale=size/54
    x-=scale*glyphs.reduce((w,r)=>w+r[2],0)/2
    for(const [sx,sy,w,h] of glyphs){
      this.c.drawImage(atlas,sx,sy,w,h,x,y-h*scale/2,w*scale,h*scale)
      x+=w*scale
    }
  }
  health(x,y,side,level,hp,max,kind,shield=0){
    const tower=kind==='tower',show=tower||hp<max||shield
    const hud=this.art.hud,ratio=clamp(hp/max,0,1)
    const w=tower?210:kind==='medium'?100:60
    if(!hud){
      // Existing local installations can still use the viewer before baking the UI.
      const bx=show?x-w/2-23:x
      if(show){
        const h=tower?42:18
        this.rect(x-w/2-3,y-h/2-3,w+6,h+6,7,'#162035')
        this.rect(x-w/2,y-h/2,w*ratio,h,5,color(side))
      }
      if(level>0){
        this.oval(bx,y,26,26,side?'#bd3447':'#126cc0','#132033')
        this.text(String(level),bx,y,30)
      }
      if(tower)this.text(String(hp),x,y,33)
    }else{
      const key=kind+side,{start,end,badge}=hud.bars[key]
      const scale=tower?3.3:3.1
      const origin=show?x:x-badge*scale
      const layer=name=>this.sprite(hud,'/hud.png',key+name,origin,y,false,scale/4)
      if(show){
        if(ratio<1){
          layer('empty')
          const c=this.c
          c.save()
          c.beginPath()
          c.rect(origin+(start-3)*scale,y-32,(3+(end-start)*ratio)*scale,64)
          c.clip()
          layer('full')
          c.restore()
        }else layer('full')
      }
      if(level>0){
        layer('badge')
        this.number(level,origin+badge*scale,y+(tower?3:-1),tower?36:31)
      }
      if(tower)this.number(hp,origin+(start+end)*scale/2,y-2,39)
    }
    if(shield)this.rect(x-w/2+18,y-24,w,8,4,'#fff4ab')
  }
  oval(x,y,w,h,fill,stroke=null,width=4){
    const c=this.c
    c.beginPath();c.ellipse(x,y,w,h,0,0,2*Math.PI)
    if(fill){c.fillStyle=fill;c.fill()}
    if(stroke){c.lineWidth=width;c.strokeStyle=stroke;c.stroke()}
  }
  line(x,y,X,Y,width,stroke){
    const c=this.c
    c.beginPath();c.moveTo(x,y);c.lineTo(X,Y);c.lineWidth=width;c.strokeStyle=stroke;c.stroke()
  }
  sprite(meta,file,index,x,y,flip=false,scale=1,turn=0){
    if(index==null)return 0
    const c=this.c,[sx,sy,w,h,ax,ay]=meta.rects[index]
    c.save();c.translate(x,y);c.rotate(turn);c.scale(flip?-scale:scale,scale)
    c.drawImage(this.images.get(file),sx,sy,w,h,-ax,-ay,w,h)
    c.restore()
    return ay*scale
  }
  motion(name,act,age,x,y,flip=false,scale=1,index=null,turn=0){
    const sheet=this.art.motion[name],clip=sheet.actions[act]
    const at=index??Math.floor(Math.max(age,0)*clip.fps/20)%clip.ids.length
    return this.sprite(sheet,'/motion/'+name+'.webp',clip.ids[at],x,y,flip,scale,turn)
  }
  towers(f,t){
    const {seat}=this.run.record
    for(const [i,[name,gx,gy]] of this.art.arena.towers.entries()){
      const side=Number(i<3),slot=i%3,king=slot===0
      const idx=side*3+slot,hp=f.hp[idx],x=this.x(gx),y=this.y(32-gy)
      const [ax,ay]=this.art.towers[name].anchor
      if(hp<=0){
        this.oval(x,y,88,48,'#32231b77')
        this.text('已摧毁',x,y,32,'#ffe6aa')
        continue
      }
      this.oval(x,y+4,king?123:90,king?72:61,'#17251455')
      const me=side^seat
      const id=me+(me?3-slot:slot)*2
      const action=side?'enemyAttack':'attack'
      const clip=this.art.motion.archer.actions[action]
      const shot=king?null:strikeFrame(this.launches.get(id),clip,t,clip.ids.length/16)
      if(shot!=null)this.motion('archer',action,0,x,y,false,1,shot)
      else this.c.drawImage(this.images.get('/tower/'+name+'.png'),x-ax,y-ay)
      const top=Math.max(48,y-ay-32)
      const level=(king?this.run.king_levels:this.run.tower_levels)?.[side]??16
      this.health(x,top,side,level,hp,this.run.frames[0].hp[idx],'tower')
      const hit=this.run.hits.findLast(h=>h[1]===idx&&h[0]<=t)
      if(hit&&t-hit[0]<14){
        const s=t-hit[0]
        this.rect(x-65,y-93-s*4,130,51,14,'#39151de0')
        this.text('−'+hit[2],x,y-68-s*4,35,'#ffc385')
      }
    }
  }

  unit(u,animation,t,progress,muzzles){
    const [uid,side,type,,gx,gy,hp,max,delay,dx,dy,,fly,shield,,rank]=u
    const {file,meta,special,clips}=this.units.get(type+'-'+side)
    const x=this.x(gx),y=this.y(gy)-(fly?62:0)
    const {action,flip}=animation,age=animation.age+progress
    const deg=angle(dx,dy),dir=1+Math.round(deg/22.5)
    const c=this.c
    c.save()
    if(delay>0)c.globalAlpha=.78
    let height
    if(meta){
      const hero=special==='hero'
      const a=hero?Math.min(clips['walk-180']?180:80,20*Math.round(deg/20)):0
      const size=hero?this.art.heroScale*this.art.arena.tile_px[0]/60:special?1:2
      const idle=hero?clips['idle-'+a]:directional(clips,'idle',dir)
      const walk=hero?clips['walk-'+a]:directional(clips,'run',dir)
      const attack=hero?clips['attack01-'+a]:directional(clips,'attack',dir)
      const fire=attack&&action==='attack'?strikeFrame(this.launches.get(uid),attack,t+progress):null
      let clip=(action==='run'&&walk)||idle||walk||Object.values(clips)[0]
      let pos=Math.floor(age*clip.fps/20)%clip.ids.length
      if(clip.turn||special==='cannon'){
        pos=Math.round(deg*(clip.ids.length-1)/180)
      }else if(hero&&delay){
        clip=clips['drop-0']
        pos=Math.floor(clip.ids.length*age/(animation.age+delay))
      }else if(fire!=null){
        clip=attack
        pos=fire
      }
      // The blue 3D sheet was rendered turning left, SC sprites turn right.
      const mirror=hero ? !delay&&!flip : flip
      this.sprite(meta,file,clip.ids[pos],x,y,mirror,size)
      if(clip.muzzle&&u[11]===2){
        const [mx,my]=clip.muzzle
        muzzles.set(uid,[x+(mirror?-mx:mx)*size,y+my*size])
      }
      const rest=clips.idle9||clips['idle-0']||idle||clip
      height=clamp(meta.rects[rest.ids[0]][5]*size,44,224)
      if(hero)height=delay?Math.max(82,meta.rects[clip.ids[pos]][5]*size):82
    }else{
      this.rect(x-55,y-108,110,124,22,'#14202deb')
      this.c.drawImage(this.images.get(file),x-45,y-101,90,106)
      height=113
    }
    c.restore()
    if(delay>0){
      c.beginPath();c.arc(x,y,24,-Math.PI/2,Math.PI*(2*age/(animation.age+delay)-.5))
      c.strokeStyle='#ffedaa';c.lineWidth=6;c.stroke()
    }
    return [x,y-height-26,side,rank??this.run.unit_levels?.[side]??16,hp,max,max>=750?'medium':'small',shield]
  }

  projectile(p,t,progress,next,muzzles){
    const [side,gx,gy,endX,endY,src,id,owner]=p
    const age=t-this.shots.get(side+'-'+id)
    const key=src<0?'tower':this.keys[src]
    const z=(this.art.motion.fx.actions[key]?.z||0)*.034
    const v=next?.shots.find(q=>q[0]===side&&q[6]===id)
    const [x0,y0]=(age===0&&muzzles.get(owner))||[this.x(gx),this.y(gy)-z]
    // Native v1 may report a projectile's launch point as its target. Use
    // consecutive observed positions, including on the final visible tick.
    const native=this.run.full?.engine==='native'
    const targetX=v?.[1]??(native?gx:endX),targetY=v?.[2]??(native?gy:endY)
    const x=lerp(x0,this.x(targetX),progress)
    const y=lerp(y0,this.y(targetY)-z,progress)
    const dir=Math.atan2(this.y(native?targetY:endY)-z-y0,this.x(native?targetX:endX)-x0)
    if(key==='tower'){
      this.motion('fx',key,age+progress,x,y,false,1.4,null,dir)
    }else if(key==='ice-spirit'){
      this.motion('fx',key,age+progress,x,y-46*Math.sin(Math.PI*(age+progress)/7))
    }else{
      const tail=age===0?Math.min(32,Math.hypot(x-x0,y-y0)):32
      this.line(x,y,x-Math.cos(dir)*tail,y-Math.sin(dir)*tail,7,side?'#ffb34b':'#b5f6ff')
      if(this.art.motion.fx.actions[key])this.motion('fx',key,age,x,y,false,1.08)
      else this.oval(x,y,12,12,color(side),'#fff1bd',3)
    }
  }

  spells(f,t,upper){
    const c=this.c
    const native=this.run.full?.engine==='native'
    for(const [side,src,phase,gx,gy,endX,endY,radius] of f.spells){
      const key=this.keys[src]||this.run.record.key
      const x=this.x(gx),y=this.y(gy)
      if(native&&key==='arrows'){
        // v1 sends every arrow, not a single area spell. Keep each position.
        if(upper)this.oval(x,y,5,9,color(side),'#fff1bd',2)
        continue
      }
      if(key==='the-log'){
        if(upper){
          const name=phase===1?'throw':'log'
          this.motion('fx',name,t,x,y,false,1.08,null,side?-Math.PI/2:Math.PI/2)
        }
        continue
      }
      if(!upper){
        const r=radius||this.data.cards[key]?.forms.base.radius||.95
        const cx=this.x(endX),cy=this.y(endY)
        c.setLineDash([18,11])
        this.oval(cx,cy,r*59,r*48,color(side)+'2b',color(side),5)
        c.setLineDash([])
      }else{
        const image=this.images.get(this.fileFor(key))
        const moving=Math.abs(gx-endX)+Math.abs(gy-endY)>.1
        if(key==='fireball'&&moving){
          const g=c.createRadialGradient(x,y,5,x,y,66)
          g.addColorStop(0,'#fffac2');g.addColorStop(.42,'#ff9d24');g.addColorStop(1,'#ff580000')
          this.oval(x,y,66,66,g)
        }else{
          const dx=moving?0:67
          c.drawImage(image,x+dx-30,y-69,60,70)
        }
      }
    }
    if(!upper)for(const [side,src,gx,gy,radius] of f.areas){
      // v1 supplies the centre and lifetime. The lab radius is a visual guide.
      const r=radius||(native&&this.data.cards[this.keys[src]]?.forms.base.radius)
      if(r>0&&r<12)this.oval(this.x(gx),this.y(gy),r*59,r*48,color(side)+'28',color(side),3)
    }
  }

  draw(current){
    if(!this.run)return
    const c=this.c,frames=this.run.frames,t=Math.floor(current),f=frames[t]
    const [left,top,w,h]=this.box()
    c.setTransform(1440/w,0,0,1920/h,-left*1440/w,-top*1920/h)
    c.drawImage(this.images.get('/arena.png'),0,0)
    if(this.grid||this.mark){
      for(let i=0;i<=18;i++){
        this.line(this.x(i),this.y(0),this.x(i),this.y(32),2,'#10203770')
        if(i<18)this.text(i,this.x(i+.5),this.y(-.5),25)
      }
      for(let i=0;i<=32;i++){
        this.line(this.x(0),this.y(i),this.x(18),this.y(i),2,'#10203770')
        if(i<32)this.text(i,this.x(-.5),this.y(i+.5),25)
      }
    }
    this.spells(f,t,false)
    this.towers(f,current)
    const next=frames[t+1]
    const sorted=f.units.map(u=>{
      const v=next?.units.find(v=>v[0]===u[0])
      if(!v||v[2]!==u[2]||Math.abs(v[4]-u[4])+Math.abs(v[5]-u[5])>1)return u
      const a=u.slice()
      for(const index of [4,5])a[index]=lerp(u[index],v[index],current-t)
      return a
    }).sort((a,b)=>a[12]-b[12]||b[5]-a[5])
    for(const u of sorted){
      const r=clamp(u[14]*72,19,84)
      this.oval(this.x(u[4]),this.y(u[5])+5,r,r*.62,'#18272152')
    }
    const progress=current-t,muzzles=new Map()
    const bars=sorted.map(u=>this.unit(u,this.animations[t].get(u[0]),t,progress,muzzles))
    this.spells(f,t,true)
    for(const p of f.shots)this.projectile(p,t,progress,next,muzzles)
    for(const bar of bars)this.health(...bar)
    // Nearby taps can share a tile before the first cost label has faded.
    const taps=new Map()
    for(const event of this.run.events){
      if(event.skill||event===this.guide||t<event.t||t-event.t>=16)continue
      const cell=event.side+':'+event.at.join(',')
      taps.set(cell,{...event,cost:event.cost+(taps.get(cell)?.cost??0)})
    }
    for(const event of taps.values()){
      const x=this.x(event.at[0]),y=this.y(event.at[1]),age=t-event.t
      const r=50+age*3
      this.oval(x,y,r,r*.8,null,color(event.side),7)
      this.rect(x-46,y+46,92,46,13,'#182234dd')
      this.text('−'+event.cost,x,y+69,33,'#f7b6ff')
    }
    if(this.mark){
      const [x,y]=this.mark
      this.rect(this.x(x),this.y(y+1),59,48,4,'#ffd963c0')
      this.oval(this.x(x+.5),this.y(y+.5),49,40,null,'#ffea91',6)
    }
    if(this.guide?.tap){
      const {tap:[x,y],at:[a,b],side}=this.guide
      const cx=this.x(x+.5),cy=this.y(y+.5),tx=this.x(a),ty=this.y(b)
      const w=this.x(1)-this.x(0),h=this.y(0)-this.y(1)
      this.rect(this.x(x),this.y(y+1),w,h,5,'#ffcf3488')
      this.oval(cx,cy,w*.64,h*.64,null,'#0e1926',13)
      this.oval(cx,cy,w*.64,h*.64,null,'#ffe474',7)
      if(a!==x+.5||b!==y+.5){
        this.line(cx,cy,tx,ty,12,'#0e1926')
        this.line(cx,cy,tx,ty,5,'#ffe474')
        this.oval(tx,ty,20,16,color(side),'#fff',5)
      }
    }
    if(!this.zoom){
      const key=this.run.record.key
      const name=this.data.cards[key].zh
      this.rect(430,8,580,60,22,'#0c1624d9')
      this.text(name+'  ·  敌方 '+(f.mana[1]/1000).toFixed(1)+' 费',720,38,34,'#ffcbbe')
      if(t===frames.length-1){
        this.rect(490,900,460,92,24,'#0c1827e0')
        this.text(this.run.ended?'对局结束':'本轮结算',720,946,46)
      }
    }
  }
}
