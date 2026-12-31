import {Arena,icon,watchIcons,matchNavigation} from './arena.js'

const el=id=>document.getElementById(id)
const names={trained:'解牌模型',standard:'常规模型',previous:'原示范',late:'延时出牌',control:'固定搜索',warmup:'原整局模型',first:'模型首选',opening:'只守首波',wait:'不出牌',
  wider:'末轮扩搜',hog:'清场接猪',block:'拦截 · 留猪',blockhog:'拦截 · 接猪',adapt:'重新解牌',fixed:'照搬原打法'}
const forms={base:'',ev1:'觉醒',hero:'精英'}
const seconds=t=>(t/20).toFixed(2)+' 秒'
const label=([,key,form])=>forms[form]+info.cards[key].zh
const own=i=>info.cards[info.deck[i]].zh
const title=s=>s.wave[3].slice(s.stage===2?0:-1).map(label).join(' + ')
const variant=s=>s.wave[3].at(-1).slice(1,3).join(':')
const heldGroups=new Map()
let gallery=null
const params=new URLSearchParams(location.search)
let info,arena,items,filtered,selected,run,changes,method,stage,page=0,seat=0,revision=0
let current=0,last=0,running=false,frameId=0,deck,handAt=''
let formChoice=''
const featured=['royal-giant','balloon','hog-rider','goblin-barrel','giant','mega-knight','pekka','goblin-drill']
function priority(s){
  const [,key,form]=s.wave[3].at(-1)
  const i=featured.indexOf(key)
  return 3*(i<0?featured.length+Object.keys(info.cards).indexOf(key):i)+['base','ev1','hero'].indexOf(form)
}
function walk(){
  const i=filtered.indexOf(selected)
  el('walk').hidden=stage<4&&!gallery
  el('priorCard').textContent=gallery?'上一局':'上一张'
  el('nextCard').textContent=gallery?'下一局':'下一张'
  el('ordinal').textContent=i<0?'选一张卡':(i+1)+' / '+filtered.length
  el('priorCard').disabled=i<=0
  el('nextCard').disabled=!filtered.length||i===filtered.length-1
}
function advance(by){
  const i=filtered.indexOf(selected)+by
  if(i<0||i>=filtered.length)return
  page=Math.floor(i/size)
  open(filtered[i],'trained',seat)
}
const size=20
const post=async(path,body)=>{
  const reply=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  const result=await reply.json()
  if(!reply.ok)throw Error(result.error||'载入失败')
  return result
}
function node(tag,text,cls){
  const n=document.createElement(tag)
  if(text!==undefined)n.textContent=text
  if(cls)n.className=cls
  return n
}
function image(key,form='base',defer=false){
  const pic=node('img')
  pic.alt=pic.title=info.cards[key].zh
  if(defer)pic.dataset.src=icon(key,form)
  else pic.src=icon(key,form)
  return pic
}
function show(text){
  el('notice').textContent=text
  el('notice').hidden=!text
}
function indexHeldGames(){
  for(const sample of items){
    if(sample.stage!==1)continue
    const key=variant(sample)
    if(!heldGroups.has(key))heldGroups.set(key,[])
    heldGroups.get(key).push(sample)
  }
  for(const group of heldGroups.values())group.sort((a,b)=>b.loss-a.loss)
}
function validation(){
  const group=heldGroups.get(variant(selected))
  const visible=group?.length&&(gallery||stage>=4&&!changes&&!run.place)
  el('validation').hidden=!visible
  if(!visible)return
  const zero=group.filter(s=>!s.loss).length
  const complete=group.filter(s=>s.complete).length
  el('heldScore').textContent='留出 '+group.length+' 组 · 两席零损 '+zero+' · 三项达标 '+complete
  el('inspect').textContent=gallery?(gallery.stage===5?'返回全量示范':'返回验收精选'):
    group[0].loss?'看最高塔损 '+group[0].loss:'查看全部起手'
}
function inspect(){
  if(gallery){
    const saved=gallery
    gallery=null
    stage=saved.stage
    filter()
    page=Math.max(0,Math.floor(filtered.indexOf(saved.sample)/size))
    list()
    return open(saved.sample,saved.method,saved.seat,null,0,saved.delay)
  }
  gallery={sample:selected,stage,seat,method,delay:run.delay}
  stage=1
  filter()
  open(filtered[0],'trained',filtered[0].loss?'worst':seat)
}
function filter(){
  const query=el('query').value.toLowerCase().trim().split(/\s+/)
  const kind=el('filterBy').value
  const held=el('held').value
  el('restrictions').hidden=el('query').hidden=!!gallery
  el('groupNote').hidden=!gallery
  if(gallery)el('groupNote').textContent=title(gallery.sample)+' · 留出起手，按两席较高塔损从高到低排列。'
  filtered=gallery?heldGroups.get(variant(gallery.sample)):items.filter(s=>{
    if(!(stage===4?s.best:stage===3?s.novel:s.stage===stage))return false
    if(stage>=4&&formChoice&&s.wave[3].at(-1)[2]!==formChoice)return false
    if(kind==='zero'?s.loss:kind==='leak'?!s.loss:kind&&!s[kind])return false
    if(held!==''&&!s.wave[1].slice(0,4).includes(+held))return false
    const text=(title(s)+' '+s.wave[3].map(m=>m[1]).join(' ')+' '+s.wave[0]).toLowerCase()
      .replaceAll('哥布林飞桶','哥布林飞桶 飞桶').replaceAll('皇家巨人','皇家巨人 黄家驹')
    return query.every(q=>text.includes(q))
  })
  if(stage>=4)filtered.sort((a,b)=>priority(a)-priority(b))
  el('bestTools').hidden=stage<4
  for(const key of ['sensitive','revised'])
    el('filterBy').querySelector('[value='+key+']').hidden=stage!==5||!items.some(s=>s[key])
  el('scopeNote').textContent=(stage===5?'包含训练起手和补搜。':'只看未参与训练的起手。')+'列表取两席较高塔损、较低残兵血量与反打。'
  for(const tab of el('scope').children)tab.classList.toggle('active',+tab.value===stage)
  page=0
  for(const tab of el('stages').children)tab.classList.toggle('active',+tab.value===Math.min(4,stage))
  list()
  walk()
}
function list(){
  const pages=Math.max(1,Math.ceil(filtered.length/size))
  el('page').textContent=(page+1)+' / '+pages
  el('total').textContent=filtered.length+' 组'
  el('prev').disabled=!page
  el('next').disabled=page+1>=pages
  const pane=el('samples')
  pane.replaceChildren()
  if(!filtered.length)pane.append(node('small','没有匹配的起手，请调整筛选。'))
  for(const s of filtered.slice(page*size,(page+1)*size)){
    const [,blue,mana,red]=s.wave
    const [,key,form,x,y]=red.at(-1)
    const btn=node('button'),text=node('span')
    const sub=blue.slice(0,4).map(own).join('、')
    text.append(node('b',title(s)))
    if(stage>=4){
      text.append(node('small',s.plan.length?s.cost+' 费 · '+s.plan.map(m=>own(m[1])).join(' → '):'留费，不出牌','line'),
        node('small','残兵 '+s.hp+' 血 · 反打 '+s.counter))
    }else text.append(node('small','('+x+', '+y+') · '+mana/1000+' 费 · '+sub))
    btn.append(image(key,form,true),text,node('b',s.loss?'−'+s.loss:'零损',s.loss?'leak':'safe'))
    btn.classList.toggle('active',s===selected)
    btn.onclick=()=>open(s,'trained',seat,null)
    pane.append(btn)
  }
  pane.scrollTop=0
  watchIcons(pane)
}
function pause(){
  cancelAnimationFrame(frameId)
  running=false
  el('play').textContent='播放'
}
function draw(t){
  if(!run)return
  current=Math.min(run.frames.length-1,Math.max(0,t))
  arena.draw(current)
  const n=Math.floor(current),f=run.frames[n]
  el('clock').textContent=seconds(n)+' / '+seconds(run.frames.length-1)
  el('seek').value=n
  el('elixir').textContent=(f.mana[0]/1000).toFixed(2)+' 费'
  const key=f.hand.join(',')+'_'+f.draw
  if(handAt!==key){
    handAt=key
    el('hand').replaceChildren(...f.hand.map(i=>i==null?node('span','补牌中','drawing'):image(info.deck[i])))
    el('draw').replaceChildren('下一张')
    if(f.draw!=null)el('draw').append(image(info.deck[f.draw]))
  }
}
function jump(t,guide=null){
  pause()
  arena.guide=guide
  draw(t)
}
function comparison(){
  const featured=stage>=4&&!changes&&!run.place
  const sequence=el('sequence')
  if(featured)el('routes').before(sequence)
  else el('decisions').after(sequence)
  const guide=el('guide')
  const timing=el('timingCheck')
  guide.hidden=!featured||!['trained','previous','late'].includes(method)
  timing.hidden=!(featured&&selected.delay&&run.delays?.length&&['trained','late'].includes(method))
  if(guide.hidden)return
  const lines=[]
  const [loss,damage,cost]=run.scores[method][seat]
  const saved=run.scores.wait[seat][0]-loss
  if(!selected.plan.length)lines.push('本局选择留费。不出牌掉 '+loss+' 点，已比较的出牌都没有更好。')
  else if(saved>0)lines.push('本席不出牌会掉 '+run.scores.wait[seat][0]+' 点，这套少掉 '+saved+' 点。')
  else if(saved===0)lines.push('本席不出牌和这套打法的塔损相同。')
  else lines.push('本席比不出牌多掉 '+(-saved)+' 点。')
  if(method==='trained'&&run.scores.previous){
    const [,oldDamage,oldCost]=run.scores.previous[seat]
    const delta=damage-oldDamage
    const fee=oldCost===cost?'费用相同':(oldCost>cost?'省 ':'多用 ')+Math.abs(oldCost-cost)+' 费'
    lines.push('与原示范相比，'+fee+'，打塔'+(delta===0?'相同':(delta>0?'多 ':'少 ')+Math.abs(delta)+' 点')+'。')
  }
  guide.textContent=lines.join('')
  if(timing.hidden)return
  const control=el('late')
  control.replaceChildren(new Option('准时 · '+selected.loss+' 点','0'))
  run.delays.forEach((pair,i)=>{
    const option=new Option('+'+seconds(i+1)+' · '+(pair?Math.max(...pair)+' 点':'无法执行'),i+1)
    option.disabled=!pair
    control.add(option)
  })
  control.value=String(run.delay)
  const {failed,first,worst,invalid}=selected.delay
  const risk=el('risk')
  risk.className=failed?'leak':'safe'
  risk.textContent=(failed?'晚 '+seconds(first)+' 首次多掉血，'+failed+' 个时刻多掉血，最高塔损 '+worst+' 点。':
    invalid===10?'没有可执行的延时。':'半秒内可执行的延时均未增加两席塔损。')+
    (invalid?'有 '+invalid+' 个时刻无法完整执行。':'')
}
function animate(now){
  if(!running)return
  draw(current+Math.min(now-last,100)*Number(el('rate').value)/50)
  last=now
  if(current>=run.frames.length-1)pause()
  else frameId=requestAnimationFrame(animate)
}
function details(){
  const [seed,,mana,red]=run.wave
  const [, ,cost,hp,healthy,counter,balance,,clear,,guards]=run.defence[seat]
  const score=run.scores[method][seat]
  const combo=selected.stage===2
  el('source').textContent=(changes?'手动试牌':run.place?'同手牌换落点':selected.demo?(selected.demo==='train'?'训练示范':'留出示范'):stage===4?'验收精选':selected.novel?'未见组合':combo?'组合验收':'单牌验收')+' · '+seed
  el('title').textContent=title(selected)
  validation()
  el('placement').hidden=!run.cells.length
  el('places').replaceChildren(...run.cells.map(([x,y],i)=>{
    const btn=node('button','('+x+', '+y+')')
    btn.classList.toggle('active',run.place===i)
    btn.onclick=()=>open(selected,i?'adapt':'trained',seat,null,i)
    return btn
  }))
  el('seat').textContent=seat?'回原席':'换边'
  el('summary').replaceChildren(node('b',(seat?'换边':'原席')+' · 塔损 '+score[0]+' · 打塔 '+score[1]),
    node('div','起始 '+mana/1000+' 费 · 防守 '+cost+' 费'+(score[2]>cost?' · 接猪 4 费':'')),
    node('div',seconds(clear)+' 清场 · 余 '+(balance/1000).toFixed(2)+' 费'),
    node('div','参防残兵 '+hp+' 血 · 至少半血 '+healthy+' 个'),
    node('div','不补猪、无人拦截时反打 '+counter))
  const routes=el('routes')
  const heading=node('small')
  heading.append(...['塔损 / 打塔','原席','换边'].map(k=>node('span',k)))
  routes.replaceChildren(heading)
  for(const key of ['trained','late','previous','standard','adapt','fixed','control','opening','first','warmup','wait','wider','hog','block','blockhog']){
    const pair=run.scores[key]
    if(!pair)continue
    const button=node('button')
    const name=key==='trained'&&selected.demo&&!changes?'示范解法':key==='control'&&combo?'沿用单牌':names[key]
    button.dataset.route=key
    button.append(node('span',name),...pair.map(([loss,gain])=>node('span',loss+' / '+gain)))
    button.classList.toggle('active',key===method)
    button.onclick=()=>open(selected,key,seat,changes,run.place,key==='late'?run.delay:0)
    routes.append(button)
  }
  const notes=[]
  if(stage>=4&&!changes&&method==='trained'){
    notes.push('每种形态从 '+(selected.demo?70:10)+' 组中按两席塔损、健康残兵与反打、用费选一局。')
    if(!selected.plan.length)notes.push('这一局未找到比留费更优的防守。')
  }
  if(!combo&&red.length>1)notes.push('此牌需要前置出牌，单牌评测从最后一张亮出才开始决策。')
  if(run.place)notes.push('两条路线面对相同的新落点。照搬时保留原场景的全部出牌、时刻和位置。')
  else if(method==='late')notes.push('整套出牌推迟 '+seconds(run.delay)+'，两席分别从开局复算。')
  else if(method==='previous')notes.push('这是同一起手下补搜前的示范。')
  else if(method==='opening')notes.push('保留第二张敌牌亮出前已经执行的步骤，之后不再补防。')
  else if(method==='wider')notes.push('只扩搜最后一次决策，不计入模型成绩。')
  else if(method.startsWith('block'))notes.push('两条拦截路线中，对手用同一张牌、同一时刻和落点拦截。')
  else if(method==='hog')notes.push('仅比较对手不再出牌的情况。')
  else if(changes)notes.push('当前为重新推演的试牌结果。')
  else if(selected.demo)notes.push('示范包含训练起手，选定后再补搜。常规模型在同一起手下最多推演 8 套。')
  else notes.push(combo?'两组第一次决策相同。对照在后续亮牌时沿用单牌模型。':'固定搜索与解牌模型每次最多比较 8 套合法出牌，含留费。')
  if(method==='trained'&&run.targets.complete)notes.push('两席都零塔损，清场时有至少半血的参防部队，之后打到了敌塔。')
  if(run.targets.extra&&['trained','hog','block','blockhog'].includes(method)){
    const [a,b]=run.targets.extra.map(v=>(v>0?'+':'')+v)
    notes.push('相同拦截下，接猪比留猪打塔伤害原席 '+a+'，换边 '+b+'。')
    notes.push(run.targets.robust?'两席都没多掉塔血。':'至少一席没有增伤或多掉了塔血。')
  }
  el('explain').textContent=notes.join('')
  comparison()
  const alive=el('survivors')
  alive.replaceChildren()
  if(!guards.length)alive.append(node('small','无存活参防部队'))
  for(const [i,remaining,cap] of guards){
    const row=node('div',undefined,'guard')
    row.append(image(info.deck[i]),own(i),node('b',remaining+' / '+cap,remaining*2>=cap?'safe':'leak'))
    alive.append(row)
  }
  const turns=el('turns')
  turns.replaceChildren()
  el('decisions').hidden=!run.turns.length
  for(const step of run.turns){
    const enemy=red.find(m=>m[0]+21===step.tick)
    const btn=node('button')
    const line=step.played.map(m=>own(m[1])).join(' → ')||'留费'
    btn.append(node('b',seconds(step.tick)+' · 看见'+label(enemy)),
      node('small',step.hand.map(own).join('、')+' · '+(step.mana/1000).toFixed(2)+' 费'),
      node('span','比较 '+step.options+' 套 · '+line))
    btn.onclick=()=>jump(step.tick)
    turns.append(btn)
  }
  const moves=el('moves')
  moves.replaceChildren()
  for(const event of run.events){
    const e=red.find(a=>a[0]===event.t)
    const name=event.side&&e?label(e):info.cards[event.key].zh
    const btn=node('button')
    btn.append(node('span',seconds(event.t)),node('b',(event.side?'敌 · ':'我 · ')+name,event.side?'enemy':'mine'),
      node('span',event.cost+' 费  ('+event.tap.join(', ')+')'))
    btn.onclick=()=>jump(event.t,event)
    moves.append(btn)
  }
}
async function open(sample,route='trained',side=0,edit=null,place=0,delay=0){
  const token=++revision
  pause()
  document.body.dataset.ready='false'
  show(edit?'正在用新手牌和落点推演两席…':'正在复算出牌…')
  try{
    const payload={seed:sample.wave[0],method:route,seat:side==='worst'?0:side,place}
    if(sample.demo)payload.demo=true
    if(route==='late')payload.delay=delay
    if(edit)payload.edit=edit
    let fresh=await post('/defend',payload)
    if(token!==revision)return
    if(side==='worst'&&fresh.scores.trained[1][0]>fresh.scores.trained[0][0]){
      payload.seat=1
      fresh=await post('/defend',payload)
    }
    side=payload.seat
    fresh.delay=delay
    if(token!==revision)return
    const state=await arena.load(fresh)
    if(token!==revision)return
    const different=selected!==sample
    selected=sample;changes=edit;run=fresh;seat=side;method=route
    run.selection=payload
    arena.attach(state)
    el('seek').max=run.frames.length-1
    if(different){
      list()
      el('samples').querySelector('.active')?.scrollIntoView({block:'nearest'})
      el('details').scrollTop=0
    }
    details()
    walk()
    jump(0)
    const routeUrl=new URLSearchParams({seed:sample.wave[0],seat,method})
    if(stage>=4)routeUrl.set('best',sample.demo?'all':'1')
    if(gallery){
      routeUrl.set('from',gallery.stage===5?'all':'1')
      routeUrl.set('fromSeat',gallery.seat)
    }
    if(place)routeUrl.set('place',place)
    if(delay)routeUrl.set('delay',delay)
    if(edit)routeUrl.set('edit',JSON.stringify(edit))
    history.replaceState(null,'','?'+routeUrl)
    show('')
  }catch(error){if(token===revision)show(error.message)}
  finally{if(token===revision)document.body.dataset.ready=String(!!run)}
}
function editor(){
  if(!run)return
  pause()
  deck=run.wave[1].slice()
  el('mana').value=run.wave[2]/1000
  el('deck').replaceChildren()
  for(const [i,c] of deck.entries()){
    const slot=node('label',i+1)
    const choice=node('select')
    info.deck.forEach((key,j)=>choice.add(new Option(own(j),j)))
    choice.value=c
    choice.onchange=()=>{
      const j=deck.indexOf(+choice.value)
      ;[deck[i],deck[j]]=[deck[j],deck[i]]
      el('deck').querySelectorAll('select')[j].value=deck[j]
    }
    slot.append(choice)
    el('deck').append(slot)
  }
  el('cells').replaceChildren()
  for(const move of run.wave[3]){
    const row=node('label')
    row.append(node('b',label(move)))
    for(const [axis,limit,value] of [['X',17,move[3]],['Y',31,move[4]]]){
      const input=node('input')
      input.setAttribute('aria-label',label(move)+' '+axis)
      Object.assign(input,{type:'number',min:0,max:limit,required:true,value})
      row.append(axis,input)
    }
    el('cells').append(row)
  }
  el('editor').showModal()
}
async function init(){
  ;[info,items]=await Promise.all([fetch('/data').then(r=>r.json()),post('/drills',{examples:true})])
  if(!items.length){show('尚无已完成逐刻复核的模型。');return}
  arena=new Arena(el('field'),info)
  matchNavigation(info,'defense',()=>run.selection)
  indexHeldGames()
  el('inspect').onclick=inspect
  info.deck.forEach((key,i)=>el('held').add(new Option('有'+own(i),i)))
  el('scope').hidden=!items.some(s=>s.demo)
  const best=['1','all'].includes(params.get('best'))
  const demo=params.get('best')==='all'&&!el('scope').hidden
  const eligible=s=>demo?s.demo:best?s.best:!s.demo
  const initial=items.find(s=>s.wave[0]===+params.get('seed')&&eligible(s))||
      (best?items.find(s=>eligible(s)&&priority(s)===0):items.find(s=>!s.demo&&s.wave[3][0][1]==='royal-giant'&&s.block&&!s.loss))||items[0]
  stage=best&&initial.best?4:initial.novel?3:initial.stage
  if(!best&&initial.stage===1&&['all','1'].includes(params.get('from'))){
    const source=params.get('from')==='all'?5:4
    const sample=items.find(s=>(source===5?s.demo:s.best)&&variant(s)===variant(initial))
    if(sample)gallery={sample,stage:source,seat:Number(params.get('fromSeat')==='1'),method:'trained',delay:0}
  }
  el('priorCard').onclick=()=>advance(-1)
  el('nextCard').onclick=()=>advance(1)
  for(const tab of el('scope').children)tab.onclick=()=>{
    const key=selected&&variant(selected)
    stage=+tab.value
    el('filterBy').value=el('held').value=''
    filter()
    const item=filtered.find(s=>variant(s)===key)||filtered[0]
    if(item){page=Math.floor(filtered.indexOf(item)/size);open(item,'trained',seat)}
  }
  for(const tab of el('forms').children)tab.onclick=()=>{
    formChoice=tab.value
    for(const btn of el('forms').children)btn.classList.toggle('active',btn===tab)
    filter()
    if(filtered.length)open(filtered[0],'trained',seat)
  }
  for(const tab of el('stages').children)tab.onclick=()=>{
    gallery=null
    stage=+tab.value
    el('filterBy').value=el('held').value=el('query').value=''
    filter()
    if(filtered.length)open(filtered[0])
  }
  for(const key of ['held','filterBy','query'])el(key).oninput=filter
  el('prev').onclick=()=>{page--;list()}
  el('next').onclick=()=>{page++;list()}
  el('seat').onclick=()=>open(selected,method,1-seat,changes,run.place,run.delay)
  el('late').onchange=()=>{
    const delay=Number(el('late').value)
    open(selected,delay?'late':'trained',seat,null,0,delay)
  }
  el('seek').oninput=event=>jump(+event.target.value)
  el('back').onclick=()=>jump(Math.ceil(current)-1)
  el('forward').onclick=()=>jump(Math.floor(current)+1)
  el('jump').onclick=()=>jump(run.defence[seat][8])
  el('grid').onclick=()=>{arena.grid=!arena.grid;el('grid').classList.toggle('active',arena.grid);draw(current)}
  el('play').onclick=()=>{
    if(running){pause();return}
    if(current>=run.frames.length-1)current=0
    arena.guide=null
    running=true;last=performance.now()
    el('play').textContent='暂停'
    frameId=requestAnimationFrame(animate)
  }
  el('edit').onclick=editor
  el('cancel').onclick=()=>el('editor').close()
  el('reset').onclick=()=>{el('editor').close();open(selected,'trained',seat)}
  el('changes').onsubmit=event=>{
    event.preventDefault()
    const cells=Array.from(el('cells').children,row=>Array.from(row.querySelectorAll('input'),a=>+a.value))
    el('editor').close()
    open(selected,'trained',seat,{blue:deck,cells,mana:Math.round(+el('mana').value*1000)})
  }
  filter()
  page=Math.floor(filtered.indexOf(initial)/size)
  let edit=null
  try{edit=JSON.parse(params.get('edit'))}catch{}
  const place=Number(params.get('place'))||0
  const route=params.get('method')||(place?'adapt':'trained')
  const delay=route==='late'?Number(params.get('delay')):0
  await open(initial,route,params.get('seat')==='1'?1:0,edit,place,delay)
}
init().catch(error=>show(error.message))
