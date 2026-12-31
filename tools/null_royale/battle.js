'use strict'
const $=id=>document.getElementById(id), canvas=$('stage'), c=canvas.getContext('2d',{alpha:false})
const imgs={}, {runs,board,sheets,sprites}=DATA
const [bx,by,bw,bh]=board.board_xywh, [tx,ty]=board.tile_px
const white='#f5f9fe', muted='#aec3d6', navy='#0d1c2a', accent='#86ebcf', orange='#ffbd72', blue='#62c6ff'
const cards=['hog-rider','musketeer','ice-golem','cannon','skeletons','ice-spirit','fireball','the-log']
const cn=['野猪骑士','火枪手','戈仑冰人','加农炮','骷髅兵','冰雪精灵','火球','复仇滚木']
const name=k=>cn[cards.indexOf(k)]||'皇家巨人'
const configs={
 auto:{keys:['auto','pair'],titles:['模型连续出牌','指定两张牌'],topic:'模型怎么守',tag:'连续决策',end:370},
 equal:{keys:['frontPair','rearPair'],titles:['前置炮 · 7 费','后退一格 · 7 费'],topic:'只改变炮位',tag:'同费对照',end:365},
 single:{keys:['single','back'],titles:['前置炮 · 3 费','后退一格 · 3 费'],topic:'只下一门炮',tag:'观察到退场',end:620},
 lane:{titles:['火枪手偏左 · 7 费','火枪手偏右 · 7 费'],topic:'火枪手横移一格',tag:'换路试解'}
}
function chooseLane(){
  const cfg=configs.lane
  cfg.keys=[8,11].map(v=>'lane-'+$('lane').value+'-'+$('gun').value+'-'+v)
  cfg.end=Math.max(...cfg.keys.map(k=>runs[k].frames.at(-1).tick))
  cfg.heading=$('lane').selectedOptions[0].text+'进攻 · '+$('gun').selectedOptions[0].text+'炮位'
}
const point=(x,y)=>[bx+tx*x,by+ty*(32-y)]
const clamp=(v,l,h)=>Math.min(h,Math.max(l,v))
const at=(run,t)=>run.frames[clamp(t-90,0,run.frames.length-1)]
const unit=(frame,key)=>frame.units.find(u=>u.key===key)
const stamp=t=>((t-90)*.05).toFixed(2)
const alpha=(a,draw)=>{c.save();c.globalAlpha=a;draw();c.restore()}
function rect(x,y,w,h,r,fill){
  if(w<=0||h<=0)return
  c.fillStyle=fill;c.beginPath();c.roundRect(x,y,w,h,Math.min(r,h/2,w/2));c.fill()
}
function text(s,x,y,size,color=white,weight=600,align='left',max=1400){
  c.font=weight+' '+size+'px "Microsoft YaHei UI","Microsoft YaHei",sans-serif'
  c.fillStyle=color;c.textAlign=align;c.textBaseline='middle'
  c.fillText(s,x,y,max)
}
function line(x,y,X,Y,color,w=2){
  c.beginPath();c.moveTo(x,y);c.lineTo(X,Y);c.strokeStyle=color;c.lineWidth=w;c.stroke()
}
function ellipse(x,y,w,h,color){
  c.fillStyle=color;c.beginPath();c.ellipse(x,y,w,h,0,0,Math.PI*2);c.fill()
}
function layer(key,action,seconds,x,y,flip=false,scale=1,turn=0,index=null){
  const {actions,rects}=sheets[key],track=actions[action]
  const frame=track.ids[index??(Math.floor(Math.max(0,seconds)*track.fps)%track.ids.length)]
  if(frame==null)return
  const [sx,sy,w,h,ax,ay]=rects[frame]
  c.save();c.translate(x,y);c.rotate(turn);c.scale(flip?-scale:scale,scale)
  c.drawImage(imgs[key],sx,sy,w,h,-ax,-ay,w,h);c.restore()
}
function health(x,y,current,max,enemy,big=false){
  const width=big?148:112,h=big?43:31
  rect(x-width/2-3,y-h/2-3,width+6,h+6,11,'#102237')
  rect(x-width/2,y-h/2,width,h,8,'#324863')
  rect(x-width/2,y-h/2,width*current/max,h,8,enemy?'#cc3e4a':'#147ccd')
  text(String(current),x,y,big?31:24,white,800,'center')
}
function towers(run,f){
  for(let i=0;i<board.towers.length;i++){
    const [key,px,py]=board.towers[i]
    const [x,y]=point(px,32-py), [ax,ay]=sprites[key].anchor
    const idx=(i+3)%6, hp=f.hp[idx], king=i%3===0
    ellipse(x,y+4,king?125:99,king?80:65,'#18352240')
    const shooting=i===3+run.tower?attack(run,'tower',f.tick,'archer','attack',x,y)
      :i===3-run.tower&&attack(run,'enemyTower',f.tick,'archer','enemyAttack',x,y)
    if(!shooting){
      c.drawImage(imgs[key],x-ax,y-ay)
    }
    health(x,y-ay-21,hp,king?7728:4858,i<3,true)
  }
}
function bearing(dx,dy){
  const degrees=Math.atan2(Math.abs(dx),dy)*180/Math.PI
  return {degrees,dir:1+Math.round(degrees/22.5),flip:dx<0}
}
const markers={musketeer:sheets.hero.actions['attack01-0'].marker,
  'royal-giant':sheets.rg.actions.attack9.marker,tower:sheets.archer.actions.attack.marker}
function prep(run){
  run.tower??=1
  run.launches={}
  const active=new Map()
  for(const f of run.frames){
    for(const s of f.shots)if(s[0]&&s[6]==='tower')s[6]='enemyTower'
    for(const source of active.keys()){
      if(!f.shots.some(s=>s[6]===source))active.delete(source)
    }
    for(const shot of f.shots){
      const source=shot[6]
      if(!active.has(source)){
        active.set(source,f.tick)
        ;(run.launches[source]??=[]).push(f.tick)
      }
      shot[7]=f.tick-active.get(source)
    }
  }
  for(const f of run.frames){
    const ice=f.shots.find(s=>s[6]==='ice-spirit')
    if(ice)run.thaw=f.tick+1+sheets.fx.actions['ice-spirit'].buffMs/DATA.tickMs
  }
}
// Pin the package marker to the first visible projectile sample. This is an
// offline animation convention. Hitpoints are always read from the simulator.
let tracePose=null
function attack(run,source,t,key,action,x,y,flip=false,scale=1){
  const clip=sheets[key].actions[action], n=clip.ids.length
  const perTick=key==='archer'?n/16:clip.fps*DATA.tickMs/1000
  for(const fire of run.launches[source]||[]){
    const frame=Math.round(clip.marker+(t-fire)*perTick)
    if(frame<0||frame>=n)continue
    // Prefer the next wind-up if an attack cycle is shorter than the source animation.
    if(t>fire&&run.launches[source].some(s=>s>fire&&Math.round(clip.marker+(t-s)*perTick)>=0))continue
    layer(key,action,0,x,y,flip,scale,0,frame)
    if(tracePose)tracePose[source]=frame
    return true
  }
  return false
}
function checkPoses(){
  let checked=0,mismatches=0
  for(const run of Object.values(runs)){
    for(const [source,marker] of Object.entries({...markers,enemyTower:sheets.archer.actions.enemyAttack.marker})){
      for(const tick of run.launches[source]||[]){
        tracePose={}
        const f=at(run,tick)
        c.save();c.translate(-2500,0)
        if(source==='tower'||source==='enemyTower')towers(run,f)
        else piece(run,f,unit(f,source))
        c.restore()
        checked++
        if(tracePose[source]!==marker)mismatches++
        tracePose=null
      }
    }
  }
  return {checked,mismatches}
}
function piece(run,f,u){
  const [x,y]=point(u.x,u.y),t=f.tick,rg=unit(f,'royal-giant')
  const prev=at(run,t-2).units.find(v=>v.id===u.id)||u
  const moving=Math.hypot(prev.x-u.x,prev.y-u.y)>.003
  const [dx,dy]=u.facing
  const dir=bearing(dx,dy)
  const born=run.plays.find(p=>p.key===u.key)?.tick||0
  const age=(t-born)/20
  const alphaDeploy=u.deploy>0?.72:1
  let offset=94
  alpha(alphaDeploy,()=>{
    if(u.key==='cannon'){
      const idx=Math.round(dir.degrees/10)
      layer('cannon','turn',0,x,y,dir.flip,1,0,idx)
      offset=126
    }else if(u.key==='musketeer'){
      const angle=20*clamp(Math.round(dir.degrees/20),0,4)
      const size=DATA.heroScale*tx/60
      if(u.deploy){
        const n=sheets.hero.actions['drop-0'].ids.length
        layer('hero','drop-0',0,x,y,false,size,0,Math.floor((t-born-1)*n/19))
      }else if(!attack(run,'musketeer',t,'hero','attack01-'+angle,x,y,dx>0,size)){
        layer('hero',(moving?'walk':'idle')+'-'+angle,age,x,y,dx>0,size)
      }
      offset=130
    }else if(u.key==='royal-giant'){
      if(!attack(run,'royal-giant',t,'rg','attack'+dir.dir,x,y,dir.flip)){
        layer('rg',(moving?'run':'idle')+dir.dir,age,x,y,dir.flip)
      }
      offset=181
      if(run.thaw&&t>=run.thaw-sheets.fx.actions['ice-spirit'].buffMs/DATA.tickMs&&t<run.thaw){
        ellipse(x,y,95,57,'#61d8ff55')
        c.strokeStyle='#b7fbff';c.lineWidth=5;c.stroke()
      }
    }else if(u.key==='skeletons'){
      const anim=(!u.deploy&&!moving&&rg)?'attack':moving?'run':'idle'
      layer('skeleton',anim+dir.dir,age+u.id*.033,x,y,dir.flip)
    }else if(u.key==='ice-spirit'){
      layer('ice',(u.deploy?'idle':'run')+dir.dir,age,x,y,dir.flip)
    }
  })
  if(u.deploy>0){
    c.lineWidth=7;c.beginPath();c.arc(x,y,29,-Math.PI/2,Math.PI*(1.5-u.deploy/10))
    c.strokeStyle='#ffe9a8';c.stroke()
  }else if(u.key==='cannon'||u.key==='royal-giant'){
    health(x,y-offset,u.hp,u.max,u.side===1)
  }
}
function combat(run,f){
  const t=f.tick
  for(const u of f.units){
    const [x,y]=point(u.x,u.y)
    const size=u.key==='royal-giant'?78:u.key==='cannon'?83:u.key==='musketeer'?37:21
    ellipse(x,y+6,size,size*.64,'#1a271f55')
    if(u.key==='cannon'&&t<163){
      c.save();c.beginPath();c.ellipse(x,y,90,74,0,0,Math.PI*2)
      c.strokeStyle='#fff3a2';c.setLineDash([15,7]);c.lineWidth=6;c.stroke();c.restore()
    }
  }
  for(const u of [...f.units].sort((a,b)=>b.y-a.y))piece(run,f,u)
  for(const [,key,phase,x0,y0] of f.spells){
    if(key==='the-log'){
      const [x,y]=point(x0,y0)
      const action=phase===1?'throw':'log'
      const start=run.frames.find(v=>v.spells.some(s=>s[1]===key&&s[2]===phase)).tick
      const track=sheets.fx.actions[action]
      const lift=phase===1?46*Math.sin(Math.PI*(t-start)/8):0
      layer('fx',action,0,x,y-lift,false,1.08,Math.PI/2,(t-start)%track.ids.length)
    }
  }
  for(const [side,x0,y0,tx0,ty0,id,source,elapsed] of f.shots){
    const [x,y]=point(x0,y0)
    const dist=Math.max(.01,Math.hypot(tx0-x0,ty0-y0))
    const ex=(tx0-x0)*tx/dist,ey=(y0-ty0)*ty/dist
    if(source==='ice-spirit'){
      layer('fx',source,elapsed/20,x,y-46*Math.sin(Math.PI*elapsed/7))
      continue
    }
    const tower=source==='tower'||source==='enemyTower'
    const z=sheets.fx.actions[tower?'tower':source].z/1000
    const Y=y-z*Math.sqrt(tx*tx-ty*ty)
    if(tower){
      layer('fx','tower',elapsed/20,x,Y,false,1.28,Math.atan2(ey,ex))
      continue
    }
    line(x-ex*.65,Y-ey*.65,x,Y,side?'#ffaf4a':'#d6f4ff',side?9:5)
    layer('fx',source,elapsed/20,x,Y)
    if(side&&(id===2||id===4)){
      c.beginPath();c.arc(x,Y,34,0,2*Math.PI);c.lineWidth=5;c.strokeStyle='#fff1a3';c.stroke()
    }
  }
  const recent=at(run,t-7)
  const i=run.tower
  if(recent.hp[i]>f.hp[i]){
    const [x,y]=point(i===1?3.5:14.5,6.5)
    const delta=i===1?160:-160
    ellipse(x,y-65,98,94,'#fe71485a')
    rect(x+delta-80,y-180,160,65,16,'#932d24')
    text('−'+(recent.hp[i]-f.hp[i]),x+delta,y-146,47,'#fff3d8',800,'center')
  }
}
function arena(x,run,t,label,tag,color,zoom){
  const f=at(run,t),w=539,h=847,top=80
  rect(x,17,44,44,12,color)
  text(tag,x+22,39,26,navy,800,'center')
  text(label,x+59,40,27)
  const end=f.tick<t
  if(end)rect(x+w-86,21,86,36,8,'#415269')
  text(end?'已结束':(run.tower===1?'左塔 ':'右塔 ')+f.hp[run.tower],x+w-(end?43:3),40,end?20:23,end?white:color,700,end?'center':'right')
  c.save()
  c.beginPath();c.roundRect(x,top,w,h,19);c.clip()
  const width=zoom?674:1157, height=width*h/w
  c.translate(x,top);c.scale(w/width,w/width)
  c.translate(-(zoom?(run.tower===1?222:1440-222-width):720-width/2),-(zoom?697:960-height/2))
  c.drawImage(imgs.field,0,0)
  towers(run,f)
  combat(run,f)
  c.restore()
  text('圣水',x+1,962,21,muted)
  const value=f.elixir/1000
  for(let j=0;j<10;j++){
    rect(x+60+30*j,951,26,23,6,'#3c3456')
    rect(x+60+30*j,951,26*clamp(value-j,0,1),23,6,'#d87cf5')
  }
  text(value.toFixed(1),x+370,962,23,'#e9afff',700)
  text('花费 '+cost(run,f.tick),x+w-2,962,23,color,700,'right')
}
function cost(run,t){return run.plays.reduce((n,p)=>n+(!p.side&&t>p.tick?p.cost:0),0)}

function notes(mode,t){
  if(mode==='lane'){
    const [a,b]=configs.lane.keys.map(k=>runs[k].outcome)
    if(t<120)return ['看火枪手的分路','皇家巨人先出，0.50 秒后放炮。','两组都在 1.50 秒补精英火枪手。']
    if(t<190)return ['只改变火枪手横坐标','A 在中线偏左，B 在中线偏右。','相同起手、相同炮位，均为人工指定。']
    const guard=a.musketeer_targets_rg?'A':'B'
    return [guard+' 的火枪手参与防守','另一组的火枪手走向对面公主塔。',
      t<configs.lane.end?'对比两条路的得失，灰标表示已结束。':
      '我方塔损相差 '+Math.abs(a.loss-b.loss)+'，对方塔损相差 '+Math.abs(a.enemy_tower_loss-b.enemy_tower_loss)+'。']
  }
  if(mode==='auto'){
    if(t<100)return ['对方中路下皇家巨人','6 费单卡进攻，之后不再补牌。','速猪在下方，双方都是 16 级。']
    if(t<120)return ['第一手都选加农炮','A 是模型首选，B 向己方退一格。','两组在同一时刻部署。']
    if(t<140)return ['同一位置补火枪手','火枪手出牌后，双方都花了 7 费。','B 到此停手，A 继续自主决策。']
    if(t<170)return ['模型补了三只骷髅兵','模型选择向中路补牌。','对照组保留这 1 费。']
    if(t<200)return ['冰雪精灵下在左桥','等待部署后，冰雪精灵跳向来敌。','A 已选 4 张牌，B 只选 2 张。']
    if(t<280)return ['看左桥的拉扯','冰雪精灵延缓了 A 的推进。','B 由加农炮和火枪手继续防守。']
    if(t<305)return ['模型又补了滚木','这波 A 共花 11 费，B 花 7 费。','接下来比较清场时间与剩余兵力。']
    if(t<364)return ['A 已守住，B 仍在打','A 在 10.75 秒清掉皇家巨人。',t<309?'B 的加农炮还在场上。':'B 的加农炮在 10.95 秒消失。']
    return ['两边都没掉塔血','A 多花 4 费，提前 2.95 秒清场。','A 还保住了加农炮和三只骷髅兵。']
  }
  if(mode==='single'){
    if(t<293)return ['下炮后双方都停手','只观察第一张解牌，直到威胁消失。','这段不代表模型会主动停止防守。']
    if(t<365)return ['两门炮先后消失','A 在 10.15 秒消失，B 多撑 0.80 秒。','皇家巨人继续瞄准左塔。']
    if(t<=410)return ['观察时间影响塔损','原片段在 16 秒结束。','B 的第二发会在 16.05 秒命中。']
    if(t<620)return ['继续统计后续命中','每发造成 490 点塔伤。','两边只剩公主塔在输出。']
    return ['两边都没能单炮守住','A 中了 8 发，B 中了 7 发。','仅适用于这组中路起手和落点。']
  }
  if(t<293)return ['两组都花 7 费','同一刻下炮，1 秒后同点补火枪手。','只把 B 的炮向己方移一格。']
  if(t<309)return ['A 的加农炮先消失','B 的加农炮还在吸引火力。','留意皇家巨人转向左塔的时刻。']
  if(t<359)return ['两边都转向左塔','B 的炮多撑了 0.80 秒。','观察下一发能否打出去。']
  if(t<364)return ['A 已射出最后一发','金圈标记飞向左塔的炮弹。','B 没有向公主塔打出这发炮弹。']
  if(t===364)return ['皇家巨人同时退场','A 还有一发炮弹在空中。','再过 0.05 秒，它才命中左塔。']
  return ['后移一格，少挨一发','两组都在 13.70 秒清场。','A 的在途炮弹在 13.75 秒命中。']
}
function panel(mode,t){
  const cfg=configs[mode],x=1144,w=434,p=x+26,right=x+w-26
  rect(x,17,w,962,20,'#172b3d')
  text('2.6 速猪  /  '+cfg.tag,p,59,21,accent,700)
  text(stamp(t)+' 秒',right,59,22,white,600,'right')
  text(cfg.topic,p,119,37)
  text(cfg.heading||'皇家巨人 · 中路桥头',p,166,23,muted,500)
  text('第 '+t+' 刻',right,166,20,muted,500,'right')
  line(p,201,right,201,'#345065')
  for(const [i,k] of cfg.keys.entries()){
    const run=runs[k],f=at(run,t),y=245+i*74
    const spent=cost(run,f.tick),loss=4858-f.hp[run.tower]
    const tag=i?'B':'A',clr=i?accent:orange
    rect(p,y-18,36,36,9,clr);text(tag,p+18,y+1,22,navy,800,'center')
    text(spent+' 费',p+52,y,24)
    text('塔损 '+loss,right,y,26,loss>0?orange:clr,700,'right')
    rect(p,y+28,382,6,3,'#394f64')
    rect(p,y+28,382*spent/11,6,3,clr)
  }
  const [msg,detail,extra]=notes(mode,t)
  text(msg,p,409,27,white,700,'left',380)
  text(detail,p,458,21,muted,500,'left',380)
  text(extra,p,495,21,muted,500,'left',380)
  line(p,536,right,536,'#345065')
  if(mode==='lane'){
    text('对方公主塔损失',p,578,23)
    for(const [i,key] of cfg.keys.entries()){
      const run=runs[key],f=at(run,t),clr=i?accent:orange,y=638+i*51
      const loss=2*4858-f.hp[4]-f.hp[5]
      text(i?'B':'A',p,y,21,clr)
      rect(p+40,y-7,235,14,6,'#314b61')
      rect(p+40,y-7,235*loss/4858,14,6,clr)
      text('−'+loss,right,y,23,white,700,'right')
    }
    const [enemy,cannon]=runs[cfg.keys[0]].plays
    const cell=v=>'('+v.x+', '+v.y+')'
    text('皇家巨人  '+cell(enemy),p,766,21,muted,500)
    text('加农炮      '+cell(cannon),p,808,21,muted,500)
    text('火枪手  A (8.5, 7.5)   B (9.5, 7.5)',p,850,20,muted,500)
    text('左下角为原点 · 换边复算 · 敌方不补牌',p,887,18,muted,400)
  }else if(mode==='auto'){
    const d=runs.auto.decisions.filter(d=>d.tick<=t&&d.legal>1).at(-1)
    text('A · 模型动作概率',p,578,23)
    text(d?stamp(d.tick)+' 秒':'等待',right,578,20,accent,600,'right')
    if(!d)text('0.50 秒时进行首次决策',p,647,21,muted,500)
    else d.top.forEach(({action,prob},i)=>{
      const y=637+i*49, j=(action-1)%48
      const label=action===0?'等待':action===97?'技能':cn[Math.floor(j/6)]+' · '+(action>48?'扩展':'')+(1+j%6)
      text(label,p,y,20,action===d.action?orange:white,600,'left',174)
      rect(p+180,y-6,109,12,6,'#314b61')
      rect(p+180,y-6,109*prob,12,6,action===d.action?orange:blue)
      text((prob*100).toFixed(1)+'%',right,y,20,white,600,'right')
    })
    text('显示最近一次有多个合法动作的决策',p,887,18,muted,400)
  }else{
    text('相同起手 · 换边复核',p,578,23)
    const pair=mode==='equal'
    const steps=pair?[[100,'两组下炮，前后相差一格'],[120,'同点补精英火枪手'],[293,'A 的加农炮消失'],[309,'B 的加农炮消失'],[359,'A 向公主塔开火'],[364,'两边的皇家巨人退场'],[365,'A 左塔受到 490 点伤害']]:
       [[100,'只部署加农炮'],[293,'A 的加农炮消失'],[309,'B 的加农炮消失'],[365,'A 左塔首次中弹'],[375,'B 左塔首次中弹'],[410,'原始观察窗口截止'],[620,'两边的皇家巨人退场']]
    const active=steps.filter(([tick])=>tick<=t).length-1
    steps.forEach(([tick,desc],i)=>{
      const y=634+i*41
      const col=i===active?accent:i<active?white:muted
      text(stamp(tick),p,y,19,col,500)
      text(desc,p+82,y,20,col,i===active?700:500,'left',302)
    })
  }
  line(p,918,right,918,'#345065')
  text('Null’s 素材　·　RoyaleSim 0.1.76',p,948,18,muted,500)
}
function paint(key,t,zoom=false){
  const cfg=configs[key]
  c.fillStyle=navy;c.fillRect(0,0,1600,1000)
  arena(20,runs[cfg.keys[0]],t,cfg.titles[0],'A',orange,zoom)
  arena(582,runs[cfg.keys[1]],t,cfg.titles[1],'B',accent,zoom)
  panel(key,t)
}
let mode='auto',cursor=215,poster=true,zoom=false,playing=false,last=0,request=0
function show(){
  const end=configs[mode].end,t=clamp(Math.floor(cursor),90,end)
  paint(mode,t,zoom)
  $('seek').max=end-90
  $('seek').value=t-90
  $('time').textContent=stamp(t)+' / '+stamp(end)+' s'
  $('play').textContent=playing?'暂停':t===end?'重播':'播放'
  $('zoom').setAttribute('aria-pressed',zoom)
  $('zoom').textContent=zoom?'查看全场':runs[configs[mode].keys[0]].tower===1?'左桥近景':'右桥近景'
  $('options').hidden=mode!=='lane'
  for(const b of document.querySelectorAll('[data-mode]'))b.setAttribute('aria-pressed',b.dataset.mode===mode)
}
function stop(t=cursor){cancelAnimationFrame(request);playing=false;poster=false;cursor=clamp(Math.floor(t),90,configs[mode].end);show()}
function loop(now){
  if(!playing)return
  cursor+=Math.min(250,now-last)/50*Number($('rate').value)
  last=now
  if(cursor>=configs[mode].end){stop(configs[mode].end);return}
  show();request=requestAnimationFrame(loop)
}
function toggle(){
  if(playing){stop();return}
  if(poster||cursor>=configs[mode].end)cursor=90
  poster=false;playing=true;last=performance.now();show();request=requestAnimationFrame(loop)
}
async function init(){
  await Promise.all(Object.entries(DATA.images).map(async([name,url])=>{
    const img=new Image();img.src=url
    await img.decode();imgs[name]=img
  }))
  for(const run of Object.values(runs))prep(run)
  chooseLane()
  $('lane').onchange=$('gun').onchange=()=>{chooseLane();stop()}
  $('play').onclick=toggle
  $('next').onclick=()=>stop(cursor+1)
  $('prev').onclick=()=>stop(cursor-1)
  $('seek').oninput=()=>stop(Number($('seek').value)+90)
  $('zoom').onclick=()=>{zoom=!zoom;show()}
  $('late').onclick=()=>{mode='equal';zoom=true;$('rate').value='.25';stop(358);toggle()}
  $('fullscreen').onclick=()=>document.fullscreenElement?document.exitFullscreen():$('wrap').requestFullscreen()
  canvas.onclick=toggle
  for(const b of document.querySelectorAll('[data-mode]'))b.onclick=()=>{
    mode=b.dataset.mode;zoom=false;$('rate').value='1';stop(90)
  }
  // A link from the offline index can open an exact pair or the last live shell.
  // Keep the comparison paused so the reader can step through the impact.
  const route=new URLSearchParams(location.search)
  if(route.get('view')==='shot'){
    mode='equal';zoom=true;cursor=364;poster=false;$('rate').value='.25'
  }else if(route.get('view')==='lane'){
    for(const id of ['lane','gun']){
      const value=route.get(id)
      if(Array.from($(id).options).some(o=>o.value===value))$(id).value=value
    }
    chooseLane()
    mode='lane';cursor=90;poster=false
  }
  window.onkeydown=e=>{
    if(e.target.matches('select,input,button,a'))return
    if(e.code==='Space'){e.preventDefault();toggle()}
    if(e.code==='ArrowRight')stop(cursor+1)
    if(e.code==='ArrowLeft')stop(cursor-1)
  }
  show()
  $('poster').hidden=true
  $('status').innerHTML='空格播放或暂停，方向键逐帧。时间从对方出牌算起。　<a href="defense.mp4">对战视频</a>　<a href="cannon.mp4">单炮视频</a>　<a href="lanes.mp4">换路视频</a>　<a href="audit/audit.json">核验数据</a>'
  const launches=Object.fromEntries(Object.entries(runs).map(([k,r])=>[k,r.launches]))
  window.review={paint,configs,checkPoses,sync:{hero:sheets.hero.glb,markers,launches},
    get state(){return {mode,cursor,playing,zoom}}}
}
init().catch(e=>{
  console.error(e)
  $('status').innerHTML='回放加载失败，请打开 <a href="defense.mp4">已导出的视频</a>。'
})


