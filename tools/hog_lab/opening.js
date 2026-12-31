import {Arena,icon,matchNavigation} from './arena.js'

const el=id=>document.getElementById(id)
const seconds=t=>(t/20).toFixed(2)+' 秒'
const mana=v=>(v/1000).toFixed(2)+' 费'
const routes={model:'模型解',reference:'参考解',wait:'不出牌'}
let info,doc,arena,selected,run,variant='model',seat=0,current=0,running=false,last=0,frameId=0,handAt='',requestId=0
let onFrame,onPosition,stopAt

async function fetchJson(path,body,signal){
  const options=body&&{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal}
  let reply
  try{
    reply=await fetch(path,options)
  }catch(error){
    if(error.name==='AbortError'||location.pathname!=='/matches'||!['8775','8776','8777'].includes(location.port))throw error
    throw Error('连不上本机对战平台。请双击项目里的「速猪原生对战.cmd」，再回到此页重试。')
  }
  if(!reply.ok)throw Error((await reply.json().catch(()=>({}))).error||'无法读取对局，请检查本地服务和存档')
  return reply.json()
}
const name=key=>info.cards[key].zh
const own=i=>name(info.deck[i])
function node(tag,text,cls=''){
  const item=document.createElement(tag)
  item.className=cls
  item.textContent=text
  return item
}
function image(key){
  const img=document.createElement('img')
  img.src=icon(key);img.alt=img.title=name(key)
  return img
}
function button(active,click){
  const b=document.createElement('button')
  b.classList.toggle('active',active)
  b.setAttribute('aria-pressed',active)
  b.onclick=click
  return b
}
const at=(key,point)=>doc.rows.filter(r=>r.enemy===key&&String(r.point)===String(point))

function choices(){
  const key=selected.enemy, card=doc.cards[key]
  el('enemy').value=key
  el('points').replaceChildren(...card.train.map((point,i)=>{
    const active=String(selected.point)===String(point)
    const b=button(active,()=>open(at(key,point)[0]))
    const label=(point[0]<9?'左':'右')+' ('+point.join(', ')+')'
    const count=card.pairs[Math.floor(i/2)].count
    b.append(label,node('small','左右共 '+count+' 次'))
    if(active)el('frequency').textContent='该镜像点占这张牌先手的 '+count+' / '+card.samples+' 次'
    return b
  }))
  el('openingList').replaceChildren(...at(key,selected.point).map(row=>{
    const b=button(row===selected,()=>open(row))
    b.dataset.seed=row.seed
    const cards=node('span','','cards')
    cards.append(...row.hand.map(i=>image(info.deck[i])))
    const damage=Math.max(...row.model_loss)
    const title=row.hand.map(own).join('、')+'，下一张'+own(row.next)
    b.title=title
    b.setAttribute('aria-label',title+'，'+mana(row.mana))
    b.append(cards,node('b',mana(row.mana)),node('small','模型 '+row.model_cost+' 费 · '+(damage?'最高塔损 '+damage:'两席零损')+' · 下张'+own(row.next)))
    return b
  }))
  const rows=doc.rows.filter(r=>r.enemy===key)
  el('stats').textContent='本牌共 '+rows.length+' 组抽查，模型 '+rows.filter(r=>!Math.max(...r.model_loss)).length+
    ' 组两席零损。点位次数来自 '+doc.source.views.toLocaleString()+' 个对手先出的真人训练视角，左右合并统计。'
}
function pause(report=true){
  cancelAnimationFrame(frameId)
  running=false
  el('play').textContent=stopAt!=null&&current===stopAt&&current<run.frames.length-1?'继续':'播放'
  if(report)onPosition?.(Math.floor(current),false)
}
function draw(t){
  if(!run)return
  current=Math.min(run.frames.length-1,Math.max(0,t))
  arena.draw(current)
  const n=Math.floor(current),f=run.frames[n]
  onFrame?.(run,n,f)
  el('clock').textContent=seconds(n)+' / '+seconds(run.frames.length-1)
  el('seek').value=n
  el('elixir').textContent=mana(f.mana[0])
  const handKey=f.hand.join(',')+'_'+f.draw
  if(handKey!==handAt){
    handAt=handKey
    el('hand').replaceChildren(...f.hand.map(i=>i==null?node('span','补牌中','drawing'):image(info.deck[i])))
    el('draw').replaceChildren('下一张')
    if(f.draw!=null)el('draw').append(image(info.deck[f.draw]))
  }
}
function seek(t,guide=null){
  pause(false)
  arena.guide=guide
  draw(t)
  onPosition?.(Math.floor(current),false)
}
function animate(now){
  if(!running)return
  const end=stopAt??run.frames.length-1
  draw(Math.min(end,current+Math.max(0,Math.min(now-last,100))*Number(el('rate').value)/50))
  last=now
  if(current>=end)pause()
  else frameId=requestAnimationFrame(animate)
}
function play(){
  if(!run||running)return
  if(current>=run.frames.length-1)current=0
  if(stopAt!=null&&current>=stopAt)stopAt=null
  arena.guide=null
  running=true;last=performance.now()
  el('play').textContent='暂停'
  onPosition?.(Math.floor(current),true)
  frameId=requestAnimationFrame(animate)
}
function details(){
  const score=run.scores.trained[seat],defence=run.defence[seat]
  const [mine,foe]=run.opening.overflow
  el('source').textContent=routes[variant]+' · '+selected.seed
  el('enemyIcon').src=icon(selected.enemy)
  el('title').textContent=name(selected.enemy)+' ('+selected.point.join(', ')+')'
  el('summary').replaceChildren((seat?'换边':'原席')+' · 起始 '+mana(selected.mana)+' · 塔损 ',node('b',score[0]),' · 用 '+score[2]+' 费')
  const metrics=[['清场时间',seconds(defence[8])],['清场余费',mana(defence[6])],
    ['己方 / 敌方溢费',(mine/1000).toFixed(2)+' / '+(foe/1000).toFixed(2)],['反打塔伤',score[1]]]
  el('metrics').replaceChildren(...metrics.map(([title,value])=>{
    const div=document.createElement('div')
    div.append(node('small',title),node('b',value))
    return div
  }))
  el('plan').replaceChildren(...run.events.map(event=>{
    const b=document.createElement('button')
    b.append(image(event.key),node('b',(event.side?'敌方':'我方')+' · '+name(event.key)),
      node('span',seconds(event.t)+' ('+event.tap.join(', ')+')'))
    b.onclick=()=>seek(event.t,event)
    return b
  }))
  if(run.events.length===1)el('plan').append(node('small','速猪留费，未出牌'))
  el('clear').onclick=()=>seek(defence[8])
  el('seat').textContent=seat?'回原席':'换边'
  for(const [id,label] of Object.entries(routes)){
    const row=el(id)
    const prefix=id==='reference'?'best':id
    const values=[label,...selected[prefix+'_loss'],selected[prefix+'_cost']??0]
    row.replaceChildren(...values.map(v=>node('span',v)))
    row.classList.toggle('active',id===variant)
    row.setAttribute('aria-pressed',id===variant)
  }
  el('explain').textContent='模型从 '+selected.candidates+' 个合法候选中选出一套。参考解按两席最高塔损、总塔损、用费依次选优。点击出牌可查看实际点击格。'
}
async function open(row,which=variant,side=seat,autoplay=false){
  const id=++requestId
  pause()
  el('notice').hidden=false
  el('notice').textContent='正在复算开局解法…'
  document.body.dataset.ready='false'
  try{
    const fresh=await fetchJson('/opening-replay',{seed:row.seed,variant:which,seat:side})
    if(id!==requestId)return
    const state=await arena.load(fresh)
    if(id!==requestId)return
    arena.attach(state)
    selected=row;variant=which;seat=side;run=fresh;handAt=''
    el('seek').max=run.frames.length-1
    choices();details();seek(0,run.events[0])
    el('notice').hidden=true
    document.body.dataset.ready='true'
    const url=new URLSearchParams({seed:row.seed,variant,seat})
    history.replaceState(null,'','?'+url)
    if(autoplay)play()
  }catch(error){
    if(id===requestId)el('notice').textContent=error.message
  }
}
function setup(data,listener,position){
  info=data;onFrame=listener;onPosition=position
  arena=info.art?new Arena(el('field'),info):null
  let remote
  el('grid').onclick=()=>{if(arena){arena.grid=!arena.grid;el('grid').classList.toggle('active',arena.grid);draw(current)}}
  el('zoom').onclick=()=>{if(arena){arena.zoom=!arena.zoom;el('zoom').textContent=arena.zoom?'全场':'近景';draw(current)}}
  el('play').onclick=()=>remote?remote.toggle():running?pause():play()
  const step=d=>remote?remote.seek(remote.time+d):seek(Math.floor(current)+d)
  el('back').onclick=()=>step(-1)
  el('forward').onclick=()=>step(1)
  el('seek').oninput=e=>remote?remote.preview(+e.target.value):seek(+e.target.value)
  el('seek').onchange=e=>remote?.seek(+e.target.value)
  el('rate').onchange=()=>remote?.speed()
  document.addEventListener('keydown',ev=>{
    if((!run&&!remote)||document.body.dataset.ready!=='true'||ev.target.closest('input,select,textarea')||ev.altKey||ev.ctrlKey||ev.metaKey)return
    if(ev.key===' '&&!ev.target.closest('button')){ev.preventDefault();el('play').click()}
    if(['ArrowLeft','ArrowRight'].includes(ev.key)){
      ev.preventDefault();step(ev.key==='ArrowLeft'?-1:1)
    }
  })
  return {
    external(controller){remote=controller},
    async load(fresh){
      if(!arena){
        const full=await fetchJson('/player-data')
        arena??=new Arena(el('field'),full)
      }
      return arena.load(fresh)
    },
    attach(state){
      arena.attach(state)
      run=state.run;handAt='';stopAt=null
      el('seek').max=run.frames.length-1
    },
    get time(){return current},get running(){return running},
    get guide(){return arena?.guide},
    get zoom(){return arena?.zoom},
    visible:tap=>arena.visible(tap),
    stop(t){stopAt=t},
    play,pause,seek
  }
}

async function init(){
  try{
    ;[info,doc]=await Promise.all([fetchJson('/data'),fetchJson('/opening-data')])
    const params=new URLSearchParams(location.search),seed=Number(params.get('seed'))
    variant=Object.hasOwn(routes,params.get('variant'))?params.get('variant'):'model'
    seat=params.get('seat')==='1'?1:0
    const first=doc.rows.find(r=>r.enemy==='hog-rider')||doc.rows[0]
    selected=doc.rows.find(r=>r.seed===seed)||first
    setup(info)
    matchNavigation(info,'opening',()=>({seed:selected.seed,variant,seat}))
    el('total').textContent=doc.rows.length+' 组留出起手'
    for(const [key,card] of Object.entries(doc.cards)){
      el('enemy').add(new Option(name(key)+' · 先手 '+card.samples+' 次',key))
    }
    el('enemy').onchange=e=>open(doc.rows.find(r=>r.enemy===e.target.value))
    el('seat').onclick=()=>open(selected,variant,1-seat)
    for(const id of Object.keys(routes))el(id).onclick=()=>open(selected,id,seat)
    await open(selected,variant,seat,params.get('play')==='1')
  }catch(error){el('notice').textContent=error.message}
}
if(location.pathname==='/matches'){
  import('./matches.js').then(m=>m.init({el,node,image,seconds,mana,fetchJson,setup,button,name,icon}))
    .catch(error=>{el('notice').textContent=error.message})
}else init()
