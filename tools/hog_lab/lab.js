import {Arena,icon,watchIcons,matchNavigation,takeMatch,transferMatch} from './arena.js'

const $=id=>document.getElementById(id)
const all=sel=>[...document.querySelectorAll(sel)]
const on=(id,f)=>$(id).addEventListener('click',f)
const kind={troop:'部队',spell:'法术',building:'建筑'}
const forms={base:'基础',ev1:'觉醒',hero:'精英'}
const formLabels={base:['基础','普通','base'],ev1:['觉醒','ev1','evo'],hero:['精英','hero']}
const alias={'royal-giant':'黄家驹 皇家巨人 家驹 rg','hog-rider':'速猪 野猪 猪骑','goblin-barrel':'飞桶 滚木桶 哥布林桶','the-log':'滚木','balloon':'气球 胖球','pekka':'大皮卡','mini-pekka':'小皮卡','x-bow':'弩','mega-knight':'超骑','graveyard':'墓园 蹦迪','musketeer':'火枪','three-musketeers':'三枪','goblin-drill':'钻机','cannon':'炮','skeleton-army':'骷髅海','skeletons':'小骷髅','elixir-collector':'水罐 采集器'}
let data,arena,run,selection,cur=0,playing=false,stamp=0,seq=0,oldHand='',mode='all',timer
let editor=[],chosen=0,custom=null
let steadyMatrix=false
let probeRequest
const at=(state=selection)=>data.rows[state.key+':'+state.form][data.lanes.indexOf(state.lane)*data.hands.length+state.hand]
const name=key=>data.cards[key].zh
const secs=t=>(t/20).toFixed(2)
const own=(i)=>data.deck[i]
const last=()=>run.frames.length-1
const coordinate=([x,y])=>'('+x+', '+y+')'
const file=(key,form='base',defer=false)=>'<img '+(defer?'data-src':'src')+'="'+icon(key,form)+'" alt="'+name(key)+'" title="'+name(key)+'">'
const ownCard=i=>i==null?'<span class="drawing">补牌中</span>':file(own(i),i===1?'hero':'base')
const bytes=n=>n>1000?(n/1024).toFixed(1)+' KiB':n+' 字节'
const laneNames=['左桥','中路','右桥']
const delayedPick=pick=>['shift','safe','paid'].includes(pick)
const premium=row=>row.window?.extra||row.window?.paid?.extra
const extraLoss=(row,pair)=>pair?.some((loss,i)=>loss>row.r[i][0])
const sensitive=row=>row.window?.loss.some(pair=>extraLoss(row,pair))

function fromLink(){
  const q=new URLSearchParams(location.search)
  const [key,form]=(q.get('card')||'').split(':')
  const lane=Number(q.get('lane')),hand=Number(q.get('hand'))-1
  if(!Object.hasOwn(data.rows,key+':'+form)||!data.lanes.includes(lane)||!data.hands[hand])
    return {key:'royal-giant',form:'base',seat:0,hand:0,lane:8,pick:'p'}
  const pick=q.get('pick'),state={key,form,lane,hand,seat:q.get('seat')==='1'?1:0}
  if(delayedPick(pick)&&q.has('lag')){
    const lag=Number(q.get('lag')),info=at(state).window
    const line=pick==='paid'?info?.paid?.safe:pick==='safe'?info?.safe:info?.loss
    if(Number.isInteger(lag)&&line?.[lag])return {...state,pick,lag}
  }
  const valid=['p','a','w'].includes(pick)||(pick==='late'&&at(state).late)
  return {...state,pick:valid?pick:'p'}
}
function setLink(){
  const {key,form,lane,hand,seat,pick}=selection
  const query=new URLSearchParams({card:key+':'+form,lane,hand:hand+1,seat,pick:pick==='custom'?'p':pick})
  if(delayedPick(pick))query.set('lag',selection.lag)
  history.replaceState(null,'','?'+query)
}

function renderMatrix(){
  const {key,form,lane,hand}=selection
  const rows=data.rows[key+':'+form],width=data.hands.length
  const labels=['起手',...data.hands.map((_,i)=>i+1)]
  const content=labels.map(label=>'<span>'+label+'</span>')
  let clean=0
  rows.forEach((row,i)=>{
    const col=i%width,line=Math.floor(i/width)
    if(col===0)content.push('<span>'+laneNames[line]+'</span>')
    const info=steadyMatrix&&row.window
    const moves=info?.plan||row.p
    const samples=info?.safe||info?.loss
    if(steadyMatrix&&row.p.length&&(!samples||samples.some(v=>!v))){
      content.push('<button disabled title="未完成延时复核">—</button>')
      return
    }
    const loss=samples?Math.max(...samples.flat()):Math.max(row.r[0][0],row.r[1][0])
    if(!loss)clean++
    const selected=data.lanes[line]===lane&&col===hand
    const plan=moves.map(([t,c])=>secs(t)+' 秒 '+name(own(c))).join(' → ')||'不出牌'
    const cost=planCost(moves),diff=cost-row.r[0][2]
    const fee=moves.length?cost+' 费':'留费'
    const change=diff>0?'加 '+diff+' 费':diff<0?'省 '+(-diff)+' 费':info?.plan?'同费备选':''
    const label=[laneNames[line]+' 起手 '+(col+1),steadyMatrix?'最高塔损 '+loss:'塔损 '+loss,fee,change,plan].filter(Boolean).join(' · ')
    content.push('<button data-case="'+i+'" title="'+label+'" aria-label="'+label+
      '" class="'+(selected?'active ':'')+(diff>0?'premium':diff<0?'economy':'')+'"><b class="'+(loss?'damage':'')+'">'+(loss||'零损')+
      '</b><small>'+fee+(diff>0?'↑':diff<0?'↓':'')+'</small></button>')
  })
  $('matrix').innerHTML=content.join('')
  $('coverage').textContent=clean+' / '+rows.length+' 两席零损'
  $('matrixHint').textContent=steadyMatrix?
    '上行是整套晚 0～0.50 秒时两席的最高塔损，下行是总费用。↑ 加费，↓ 省费。点格子看这套出牌的准时回放。':
    '上行是换边后较高的我方塔损，下行是用费。点任一格看候选解法。'
}

function planCost(moves){
  return moves.reduce((total,[,card])=>total+data.cards[own(card)].cost,0)
}

function toast(msg){
  $('toast').textContent=msg;$('toast').hidden=false
  clearTimeout(timer);timer=setTimeout(()=>$('toast').hidden=true,3800)
}
function active(parent,node){
  for(const b of all('#'+parent+' button'))b.classList.toggle('active',b===node)
}
const normalize=text=>text.toLowerCase().replace(/[\s-]+/g,'')
function matchesCard(key,c,form,query){
  const names=[key,c.zh,c.en].map(normalize)
  const short=(alias[key]||'').split(' ').map(normalize)
  if([...names,...short].some(n=>n.includes(query)))return true
  return formLabels[form].some(prefix=>{
    if(!query.startsWith(prefix))return false
    const text=query.slice(prefix.length)
    return names.some(n=>n.includes(text))||short.includes(text)
  })
}
function selectList(){
  const query=normalize($('search').value),type=$('kind').value,filter=$('filter').value
  const list=$('list'),items=[]
  for(const [key,c] of Object.entries(data.cards)){
    if(type&&type!==c.kind)continue
    for(const form of Object.keys(c.forms)){
      if((mode!=='all'&&mode!==form)||(query&&!matchesCard(key,c,form,query)))continue
      const ident=key+':'+form
      const row=at({...selection,key,form})
      const [a,b]=row.r
      if((filter==='clean'&&(a[0]||b[0]))||(filter==='loss'&&!(a[0]||b[0]))||
        (filter==='spell'&&!row.spell)||
        (filter==='late'&&!row.late?.some((s,i)=>s[0]>row.r[i][0]))||
        (filter==='sensitive'&&!sensitive(row))||
        (filter==='interior'&&(!sensitive(row)||extraLoss(row,row.window.loss.at(-1))))||
        (filter==='safe'&&(!row.window?.plan||row.window.extra))||
        (filter==='extra'&&!premium(row))||
        (filter==='onlyPaid'&&!row.window?.extra)||
        (filter==='both'&&!row.window?.paid)||
        (filter==='unresolved'&&(!sensitive(row)||row.window.plan))||
        (filter==='review'&&!row.r.some((s,i)=>s[0]>(row.spell?.[i]??0)))||
        (filter==='diff'&&a[0]===b[0]&&a[1]===b[1])||
        (filter==='cycle'&&!row.p.some(x=>!data.hands[selection.hand].slice(0,4).includes(x[1]))))continue
      const badge=form==='base'?'':'<em class="'+form+'">'+forms[form]+'</em>'
      items.push('<button data-id="'+ident+'" title="'+forms[form]+' '+c.zh+' · '+c.cost+' 费">'+
        file(key,form,true)+badge+'<span>'+c.zh+'</span></button>')
    }
  }
  $('count').textContent=items.length+' / '+Object.keys(data.rows).length
  list.innerHTML=items.join('')||'<p>没有匹配的卡牌。试试清除搜索或筛选条件。</p>'
  watchIcons(list)
  markCard()
}
function markCard(){
  const node=document.querySelector('[data-id="'+selection.key+':'+selection.form+'"]')
  active('list',node)
}

function renderHeader(){
  const {key,form,lane,hand,seat}=selection,c=data.cards[key]
  $('name').textContent=c.zh
  $('foe').src=icon(key,form)
  const event=run.events.find(r=>r.key===key&&!r.skill&&r.side)
  $('type').textContent=forms[form]+' · '+kind[c.kind]+' · '+(event?.cost??c.cost)+' 费'
  $('swap').textContent=seat?'换边中 · 还原':'换边复盘'
  $('swap').classList.toggle('active',!!seat)
  active('lanes',document.querySelector('[data-lane="'+lane+'"]'))
  active('hands',document.querySelector('[data-hand="'+hand+'"]'))
  $('opening').innerHTML=data.hands[hand].slice(0,5).map((i,j)=>'<span>'+ownCard(i)+(j===4?'下一张':name(own(i)))+'</span>').join('')
  $('preset').hidden=!(key==='royal-giant'&&form==='base'&&hand===0&&lane===8)
  $('tested').textContent=at().n+' 次换边对照'
  renderMatrix()
  $('source').textContent='训练场、塔和单位图集来自你提供的 Null’s Royale 安装包。本机卡表提供卡图。小图省略部分挂件，特殊混合效果和未标记的动作时序近似显示。法术范围和彩色弹道用于示意，判定、血量和费用取自引擎。'
}

function planChanges(original,other,label){
  if(original.length!==other.length||original.some(([,c],i)=>other[i][1]!==c))
    return label+'顺序为'+other.map(([t,c])=>secs(t)+' 秒'+name(own(c))).join('、')+'。'
  const dt=other[0][0]-original[0][0]
  const unchanged=(i,x,y)=>other[i][2]===x&&other[i][3]===y
  if(original.length>1&&original.every(([t,,x,y],i)=>other[i][0]===t+dt&&unchanged(i,x,y)))
    return label+'把整套出牌'+(dt>0?'推迟':'提前')+' '+secs(Math.abs(dt))+' 秒，落点不变。'
  const edits=[]
  original.forEach(([t,c,x,y],i)=>{
    const [next,,u,v]=other[i],changes=[]
    if(t!==next)changes.push('从 '+secs(t)+' 秒改到 '+secs(next)+' 秒')
    if(!unchanged(i,x,y))changes.push('从 '+coordinate([x,y])+' 移到 '+coordinate([u,v]))
    if(changes.length)edits.push(name(own(c))+changes.join('，'))
  })
  return label+'将'+edits.join('，')+'。'
}

function renderDelays(row){
  const box=$('delayWindow'),grid=$('delays'),info=row.window
  const {pick,lag}=selection
  box.hidden=!info
  grid.replaceChildren()
  if(!info){box.open=false;return}
  if(delayedPick(pick))box.open=true
  const good=info.loss.filter(pair=>pair&&!extraLoss(row,pair)).length
  const label=info.extra?'加费对照':'备选'
  const hint=(info.plan&&!info.extra?' · 有备选':'')+(premium(row)?' · 加 '+premium(row)+' 费':'')
  $('stability').textContent=good+' / 11 不多掉血'+hint
  $('stability').classList.toggle('sensitive',good<11)
  const original=pick==='p'?0:pick==='late'?10:pick==='shift'?lag:null
  const lines=[['shift','候选',row.p,info.loss,original]]
  if(info.plan)lines.push(['safe',info.extra?'加费':'备选',info.plan,info.safe,pick==='safe'?lag:null])
  if(info.paid)lines.push(['paid','加费',info.paid.plan,info.paid.safe,pick==='paid'?lag:null])
  for(const [line,label,plan,losses,selected] of lines){
    const cost=planCost(plan)
    const tag=document.createElement('span')
    tag.innerHTML=label+'<small>'+cost+' 费</small>'
    grid.append(tag)
    losses.forEach((pair,i)=>{
      const button=document.createElement('button')
      button.dataset.line=line
      button.dataset.lag=i
      button.classList.toggle('active',selected===i)
      button.disabled=!pair
      const desc=pair?'原席掉 '+pair[0]+'，换边掉 '+pair[1]:'不可用'
      button.title=label+'晚 '+secs(i)+' 秒，'+desc
      button.setAttribute('aria-label',button.title)
      button.setAttribute('aria-pressed',selected===i)
      button.innerHTML=(i?'+'+secs(i):'准时')+'<b class="'+(extraLoss(row,pair)?'damage':'')+'">'+
        (pair?Math.max(...pair)||'零损':'—')+'</b>'
      grid.append(button)
    })
  }
  const first=info.loss.findIndex(pair=>extraLoss(row,pair))
  let note=first<0?'这 11 个时刻，候选在两席都没有多掉血。':'候选首次多掉血在晚 '+secs(first)+' 秒。'
  if(info.plan){
    note+=planChanges(row.p,info.plan,label)
    if(info.paid)note+=planChanges(row.p,info.paid.plan,'加费对照')
    if(premium(row))note+='加费对照比原候选多花 '+premium(row)+' 费。'
    note+='替代方案各自推迟 0～0.50 秒，两席都没有多掉血。'
  }else if(first>=0)note+='本轮未找到最多多花 2 费且 11 个时刻都守得住的方案。'
  $('windowNote').textContent=note
}

function renderTradeoff(){
  const box=$('tradeoff'),{safe,paid}=run.comparison||{}
  box.hidden=!safe||!paid
  box.textContent=''
  if(box.hidden)return
  const change=n=>n===0?'不变':(n>0?'多 ':'少 ')+Math.abs(n)+' 点'
  const [first,second]=paid.map(([loss,gain],i)=>
    '我方塔损'+change(loss-safe[i][0])+'，反打'+change(gain-safe[i][1]))
  const gap=paid[0][2]-safe[0][2]
  box.textContent='同一延时下，加费方案比备选多花 '+gap+' 费。'+
    (first===second?'两席'+first+'。':'原席'+first+'。换边'+second+'。')
}

function renderResult(){
  const {key,form,seat,hand,pick}=selection
  const row=at(),[loss,gain,cost]=run.result
  const options=[['p',row.p.length?'候选解法':'候选 · 留费',row.r]]
  if(row.late)options.push(['late','晚半秒',row.late.map((s,i)=>[...s,row.r[i][2]])])
  if(delayedPick(pick)){
    const labels={shift:'候选',safe:row.window.extra?'加费':'备选',paid:'加费'}
    for(const [line,pair] of Object.entries(run.comparison||{[pick]:run.pair})){
      if(line==='shift'&&(selection.lag===0||selection.lag===10&&row.late)){
        const base=options[selection.lag===0?0:1]
        base[0]='shift'
        base[2]=pair
        continue
      }
      options.push([line,labels[line]+' +'+secs(selection.lag)+'s',pair])
    }
  }
  options.push(['a','对照出牌',row.v],['w','不出牌',row.w])
  if(custom)options.push(['custom','我的试解',custom.pair])
  $('choices').innerHTML=options.map(([id,title,pair])=>{
    const [a,b,c]=pair[seat]
    return '<button data-pick="'+id+'" class="'+(id===pick?'active':'')+'"><span>'+title+'</span><span>'+c+
       '</span><span>'+a+'</span><span>'+b+'</span></button>'
  }).join('')
  const saved=row.w[seat][0]-loss,other=run.pair[1-seat]
  const equal=loss===other[0]&&gain===other[1]
  const change=loss-row.r[seat][0]
  const message=pick==='late'||(pick==='shift'&&selection.lag===10)?'我方每步晚 0.50 秒，比候选'+
      (change?(change>0?'多掉 ':'少掉 ')+Math.abs(change)+' 点塔血。':'塔损相同。'):
    pick==='w'?'不出牌时，我方共掉 '+loss+' 点塔血。':
    saved>0?'花 '+cost+' 费，'+(loss?'我方掉 <b>'+loss+'</b>，':'<b>零塔损</b>，')+'少掉 '+saved+' 点。':
    saved<0?'比不出牌多掉 '+(-saved)+' 点塔血。':
    gain>0?'我方塔损相同，反打 '+gain+' 点。':cost?'与不出牌相比未减少塔损。':'这轮可以留费。'
  $('result').innerHTML=message+(equal?'两席塔损一致。':'另一席我方掉 '+other[0]+'，对方掉 '+other[1]+'。')
  const hits=run.hits.filter(h=>h[1]<3&&h[2]>0)
  let reference=''
  if(row.spell){
    const direct=row.spell[seat],diff=loss-direct
    reference='同位置单放'+name(key)+'，塔损 '+direct+'。'+
      (diff===0?'本局与参照相同。':'本局比参照'+(diff>0?'多':'少')+'掉 '+Math.abs(diff)+' 点。')
  }else if(key==='the-log'){
    reference='对手只放滚木，不出牌时塔损 '+row.w[seat][0]+'。'
  }else if(key==='goblin-drill'&&hits.length){
    const [first,,amount]=hits[0],later=hits.slice(1).reduce((sum,h)=>sum+h[2],0)
    reference='钻机在 '+secs(first)+' 秒造成首笔塔损 '+amount+' 点，'+
      (later?'后续再掉 '+later+' 点。':'后续没有再掉血。')
  }
  $('reference').textContent=reference
  $('reference').hidden=!reference
  renderTradeoff()
  renderDelays(row)
  const moves=run.events.map((event,i)=>{
    const {key:k,side,t,cost,at:pos,tap,skill}=event
    const moved=tap&&(pos[0]!==tap[0]+.5||pos[1]!==tap[1]+.5)
    const place=skill?'发动技能':coordinate(tap)+(moved?' → '+coordinate(pos):'')
    return '<button data-t="'+t+'" class="'+(side?'red':'')+'"><time>'+secs(t)+' s</time>'+
      file(k,side&&k===key?form:!side&&k==='musketeer'?'hero':'base')+
      '<b>'+(side?'敌':'我')+' · '+name(k)+'</b>'+cost+' 费<span>'+place+'</span></button>'
  })
  if(hits.length){
    const [tick,slot,amount]=hits.at(-1)
    moves.push('<button class="hit" data-t="'+(tick-1)+'">末次命中前一刻　'+secs(tick-1)+' s　'+['国王塔','左塔','右塔'][slot]+' −'+amount+'　›</button>')
  }
  $('events').innerHTML=moves.join('')
  $('probe').open=false
  $('probe').hidden=!run.record.plan.length
  $('moveIndex').innerHTML=run.record.plan.map(([t,c],i)=>
    '<option value="'+i+'">第 '+(i+1)+' 手 · '+name(own(c))+'　'+secs(t)+' 秒</option>').join('')
  $('ticks').replaceChildren()
  const help=[]
  if(run.record.plan.some(p=>!data.hands[hand].slice(0,4).includes(p[1])))help.push('先过牌，再用新转到手里的牌。')
  if(run.events.some(x=>x.tap&&x.at.some((p,i)=>p!==x.tap[i]+.5)))help.push('箭头前是点击格，后面是实际中心。')
  if(data.pressure.includes(key)&&hand===4)help.push('注意野猪是否被建筑吸引，比较同路与换路造成的塔伤。')
  if(key==='goblin-barrel'&&form==='ev1')help.push('觉醒飞桶同时进攻两路，留意另一侧公主塔。')
  else if(key==='mirror')help.push(form==='ev1'?'先下飞桶，镜像后的第二波分两路进攻。':'镜像复制上一张飞桶，留意第二波的解牌。')
  else if(key==='graveyard')help.push('骑士先顶塔，墓园持续召唤骷髅兵。')
  else if(key==='clone')help.push('克隆配合亡灵大军。')
  else if(key==='balloon')help.push('加农炮用来拉气球，输出靠对空单位和公主塔。留意死亡炸弹。')
  else if(key==='elixir-collector')help.push('敌方先用冰雪精灵过牌，再放收集器。')
  else if(data.cards[key].kind==='spell'&&run.events.some(e=>e.side&&e.key==='hog-rider'))
    help.push('敌方先下野猪再配合法术，塔损包括直伤。')
  if(!run.record.plan.length&&loss)help.push('未出牌，仍有塔损。')
  if(run.result[4])help.push('到达观察上限，仍有单位或效果。')
  const desc=data.cards[key].forms[form]
  if(desc.evo)help.push(desc.evo)
  if(desc.ability)help.push((run.result[6]?'已开技能。':'本局未开技能。')+desc.ability)
  if(arena.missing.size)help.push('本局有 '+arena.missing.size+' 种单位用卡图表示。')
  if(arena.shared.size)help.push('本局有 '+arena.shared.size+' 种单位共用基础动作。')
  $('explain').textContent=help.join(' ')||'点出牌步骤可定位到对应时刻。'
  $('marks').innerHTML=run.events.map(v=>'<i class="'+(v.side?'red':'')+'" style="left:'+(100*v.t/last())+'%"></i>').join('')
}

async function probeMove(){
  probeRequest?.abort()
  if(!$('probe').open||!run.record.plan.length)return
  const controller=probeRequest=new AbortController()
  const index=Number($('moveIndex').value),group=seq
  const [start]=run.record.plan[index]
  play(false)
  $('ticks').innerHTML='<span>正在复算两个席位…</span>'
  try{
    const res=await fetch('/timing',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...run.record,index}),signal:controller.signal})
    const samples=await res.json()
    if(!res.ok)throw new Error(samples.error)
    if(controller.signal.aborted||group!==seq)return
    const buttons=samples.map(([t,pair])=>{
      const b=document.createElement('button')
      b.dataset.t=t
      b.classList.toggle('active',t===start)
      b.disabled=!pair
      const loss=pair&&Math.max(pair[0][0],pair[1][0])
      const describe=pair?pair.map(([a,d],i)=>(i?'换边':'原席')+'我方掉 '+a+'，对方掉 '+d).join('。'):'该时刻不可用'
      b.title=secs(t)+' 秒　'+describe
      b.setAttribute('aria-label',b.title)
      b.innerHTML=secs(t)+'<b class="'+(loss?'damage':'')+'">'+(pair?loss||'零损':'—')+'</b>'
      b.onclick=async()=>{
        const plan=run.record.plan.map(step=>step.slice())
        plan[index][0]=t
        if(await load({pick:'custom',plan},false,false)){
          showMove(run.events.filter(e=>!e.side)[index])
          if(innerWidth<=715)$('player').scrollIntoView({block:'start'})
        }
      }
      return b
    })
    $('ticks').replaceChildren(...buttons)
  }catch(error){
    if(!controller.signal.aborted&&group===seq)$('ticks').innerHTML='<span>复算失败，请检查本机服务。</span>'
  }
}
function draw(){
  if(!run)return
  const t=Math.floor(cur),f=run.frames[t]
  arena.draw(cur)
  $('clock').textContent=secs(t)+' s'
  $('time').textContent=(t/20).toFixed(1)+' / '+(last()/20).toFixed(1)+' s'
  $('seek').value=t
  $('mana').textContent=(f.mana[0]/1000).toFixed(1)
  $('gauge').style.width=(f.mana[0]/100)+'%'
  $('liveLoss').textContent=17444-f.hp[0]-f.hp[1]-f.hp[2]
  const signature=f.hand.join(',')+'|'+f.draw
  if(signature!==oldHand){
    oldHand=signature
    $('hand').innerHTML=f.hand.map(ownCard).join('')
    $('draw').innerHTML=f.draw==null?'':ownCard(f.draw)+'下一张'
  }
  const steps=all('#events button')
  const node=steps.findLast(b=>Number(b.dataset.t)<=t)
  for(const b of steps)b.classList.toggle('active',b===node)
}
function play(start){
  playing=start
  if(start){
    closeGuide()
    if(cur>=last())cur=0
    stamp=performance.now()
  }
  $('play').textContent=start?'暂停':'播放'
}
function closeGuide(){
  arena.guide=null
  $('moveHelp').hidden=true
}
function showMove(event){
  seek(event.t)
  const {tap,at:pos,side,key,skill,cost}=event
  const shifted=tap&&pos.some((p,i)=>p!==tap[i]+.5)
  const mana=run.frames[event.t].mana[side]/1000
  const place=tap?'点击 '+coordinate(tap)+(shifted?' → 实际中心 '+coordinate(pos):''):'发动技能'
  if(!side&&!$('probe').open)$('moveIndex').value=String(run.record.plan.findIndex(p=>p[0]===event.t))
  $('moveHelp').innerHTML=(side?'敌方':'我方')+' · '+name(key)+'　'+place+
    '<small>出牌前 '+mana.toFixed(2)+' 费　消耗 '+cost+' 费</small>'
  $('moveHelp').hidden=false
  if(skill)return
  // Both towers can be under attack. A cropped view can hide the second tap.
  if(arena.zoom&&!arena.visible(tap)){
    arena.zoom=false
    $('zoom').textContent='近景'
  }
  arena.guide=event
  draw()
}
function seek(value){
  if(!run)return
  closeGuide()
  play(false)
  cur=Math.max(0,Math.min(last(),value))
  draw()
}
function animate(now){
  if(playing&&run){
    cur=Math.min(last(),cur+Math.min(150,Math.max(0,now-stamp))/50*Number($('speed').value))
    stamp=now
    draw()
    if(cur>=last())play(false)
  }
  requestAnimationFrame(animate)
}
async function load(next={},keep=false,auto=true,recordFile=null){
  const id=++seq
  probeRequest?.abort()
  document.body.dataset.ready='false'
  play(false)
  $('busy').textContent=recordFile?'正在读取对局…':'本机推演中…';$('busy').hidden=false
  $('save').disabled=true
  $('nextMove').disabled=true
  try{
    let choice={...selection,...next}
    if(recordFile){
      if(recordFile.size>65536)throw new Error('请选择不超过 64 KiB 的对局文件')
      try{choice=JSON.parse(await recordFile.text())}
      catch{throw new Error('无法读取 JSON 对局指令')}
      if(id!==seq)return
      if(data.matches&&['hog26.match/1','hog26.match/2'].includes(choice?.format))
        return await transferMatch(choice,'/matches')
      if(recordFile.size>4096)throw new Error('请选择不超过 4 KiB 的全卡指令文件')
      if(!choice||choice.version!==data.version||choice.pick!=='custom'||!Array.isArray(choice.plan))
        throw new Error('无法识别这份记录或规则版本不一致')
      $('busy').textContent='本机推演中…'
    }
    const request={...choice}
    if(request.pick==='custom'&&!request.plan)request.plan=custom?.plan
    const res=await fetch('/replay',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)})
    const response=await res.json()
    if(!res.ok)throw new Error(response.error||'无法读取这组对局')
    if(id!==seq)return
    const state=await arena.load(response)
    if(id!==seq)return
    const changed=['key','form','hand','lane'].some(k=>choice[k]!==selection[k])
    if(changed)custom=null
    if(choice.pick==='custom')custom={plan:response.record.plan,pair:response.pair}
    const {key,form,hand,lane,seat,pick}=choice
    selection={key,form,hand,lane,seat,pick}
    if(delayedPick(pick))selection.lag=choice.lag
    run=response
    arena.attach(state)
    closeGuide()
    $('editor').replaceChildren()
    $('manual').hidden=true;$('compare').hidden=false
    $('field').style.cursor=''
    if($('filter').value&&changed)selectList()
    else markCard()
    if(recordFile&&!document.querySelector('#list .active')){
      $('search').value=$('filter').value=$('kind').value=''
      mode='all'
      active('forms',document.querySelector('[data-form="all"]'))
      selectList()
    }
    if(recordFile)document.querySelector('#list .active')?.scrollIntoView({block:'nearest'})
    renderHeader();renderResult();setLink()
    $('seek').max=last()
    cur=keep?Math.min(cur,last()):0
    draw()
    play(auto&&cur<last())
    $('busy').hidden=true
    $('save').disabled=false
    $('nextMove').disabled=!run.record.plan.length
    document.body.dataset.ready='true'
    return true
  }catch(error){
    if(id!==seq)return
    const msg=error.message==='Failed to fetch'?'请重新启动「速猪全卡复盘.cmd」，然后刷新页面。':error.message
    if(recordFile)toast('导入失败。'+msg)
    else if(!$('manual').hidden)$('invalid').textContent=msg
    else toast(msg)
    $('busy').textContent=msg
    $('busy').hidden=!!run
    $('save').disabled=!run||!$('manual').hidden
    $('nextMove').disabled=!run?.record.plan.length||!$('manual').hidden
    document.body.dataset.ready=run?'true':'error'
    if(!run)console.error(error)
  }
}

function pickStep(index){
  chosen=index
  arena.mark=editor[index]?.slice(2)||null
  all('.entry').forEach((row,i)=>row.classList.toggle('active',i===index))
  draw()
}
function edit(){
  const deck=data.hands[selection.hand].slice()
  $('editor').replaceChildren()
  $('invalid').textContent=''
  for(const [i,step] of editor.entries()){
    const div=document.createElement('div')
    div.className='entry'
    if(!deck.slice(0,4).includes(step[1]))step[1]=deck[0]
    div.innerHTML='<label>出牌<select class="card">'+deck.slice(0,4).map(c=>
      '<option value="'+c+'" '+(step[1]===c?'selected':'')+'>'+name(own(c))+'</option>').join('')+
      '</select></label><label>秒<input type="number" class="seconds" min=".5" max="24" step=".05" value="'+secs(step[0])+'"></label>'+
      '<label>横格<input type="number" class="x" min="0" max="17" value="'+step[2]+'"></label>'+
      '<label>纵格<input type="number" class="y" min="0" max="31" value="'+step[3]+'"></label>'+
      '<button aria-label="删除第 '+(i+1)+' 步">×</button>'
    $('editor').append(div)
    div.onfocusin=()=>pickStep(i)
    div.onclick=()=>{if(div.isConnected)pickStep(i)}
    div.querySelector('select').onchange=ev=>{step[1]=Number(ev.target.value);chosen=i;edit()}
    div.querySelectorAll('input').forEach((el,j)=>el.oninput=()=>{
      step[[0,2,3][j]]=j?el.valueAsNumber:el.valueAsNumber*20
      if(Number.isFinite(step[2]+step[3]))pickStep(i)
    })
    div.querySelector('button').onclick=()=>{editor.splice(i,1);chosen=Math.max(0,i-1);edit()}
    deck[deck.indexOf(step[1])]=deck.splice(4,1)[0]
    deck.push(step[1])
  }
  $('add').disabled=editor.length>=8
  pickStep(chosen)
}

function handlers(){
  $('probe').ontoggle=probeMove
  $('moveIndex').onchange=probeMove
  on('browse',()=>{$('library').classList.add('visible');$('search').focus()})
  on('close',()=>$('library').classList.remove('visible'))
  $('search').oninput=selectList
  $('kind').onchange=$('filter').onchange=selectList
  on('forms',ev=>{
    const b=ev.target.closest('button')
    if(!b)return
    mode=b.dataset.form;active('forms',b);selectList()
  })
  on('list',ev=>{
    const b=ev.target.closest('button')
    if(!b)return
    const [key,form]=b.dataset.id.split(':')
    $('library').classList.remove('visible')
    $('analysis').scrollTop=0
    load({key,form,pick:'p'})
  })
  on('lanes',ev=>{
    if(ev.target.dataset.lane)load({lane:+ev.target.dataset.lane,pick:'p'})
  })
  on('hands',ev=>{
    if(ev.target.dataset.hand)load({hand:+ev.target.dataset.hand,pick:'p'})
  })
  on('matrixMode',ev=>{
    const b=ev.target.closest('button')
    if(!b)return
    steadyMatrix=b.dataset.mode==='steady'
    active('matrixMode',b)
    for(const tab of all('#matrixMode button'))tab.setAttribute('aria-pressed',tab===b)
    renderMatrix()
  })
  on('matrix',ev=>{
    const button=ev.target.closest('button')
    if(!button)return
    const i=Number(button.dataset.case),n=data.hands.length
    const next={lane:data.lanes[Math.floor(i/n)],hand:i%n}
    const alternate=steadyMatrix&&at({...selection,...next}).window?.plan
    load({...next,pick:alternate?'safe':'p',lag:0})
  })
  on('delays',async ev=>{
    const b=ev.target.closest('button')
    if(!b)return
    const lag=Number(b.dataset.lag)
    let pick=b.dataset.line
    if(!at().window.plan){
      if(pick==='shift'&&lag===0)pick='p'
      if(pick==='shift'&&lag===10&&at().late)pick='late'
    }
    if(await load({pick,lag},cur<last(),playing||cur===last())){
      if(innerWidth<=715)$('player').scrollIntoView({block:'start'})
    }
  })
  on('choices',ev=>{
    const b=ev.target.closest('button')
    if(b)load({pick:b.dataset.pick},cur<last(),playing||cur===last())
  })
  on('swap',()=>load({seat:1-selection.seat},cur<last(),playing||cur===last()))
  for(const [key,y] of [['rearPair',9],['frontPair',10]]){
    on(key,()=>load({pick:'custom',plan:[[10,3,8,y],[30,1,8,7]]},cur<last(),playing||cur===last()))
  }
  on('events',ev=>{
    const b=ev.target.closest('button')
    if(!b)return
    const event=run.events[all('#events button').indexOf(b)]
    if(event)showMove(event)
    else seek(+b.dataset.t)
  })
  on('nextMove',()=>{
    const moves=run.events.filter(e=>!e.side)
    const event=moves.find(e=>e.t>cur)||moves[0]
    if(event)showMove(event)
  })
  on('play',()=>{if(run)play(!playing)})
  on('restart',()=>{if(run){seek(0);play(true)}})
  on('back',()=>seek(Math.floor(cur)-1))
  on('step',()=>seek(Math.floor(cur)+1))
  $('seek').oninput=()=>seek(+$('seek').value)
  on('grid',()=>{arena.grid=!arena.grid;$('grid').classList.toggle('active',arena.grid);draw()})
  on('zoom',()=>{arena.zoom=!arena.zoom;$('zoom').textContent=arena.zoom?'全场':'近景';draw()})
  on('full',async()=>{
    if(document.fullscreenElement)await document.exitFullscreen()
    else if($('player').requestFullscreen)await $('player').requestFullscreen()
    else toast('当前浏览器不支持全屏，请用近景查看。')
  })
  document.addEventListener('keydown',ev=>{
    if(!run||document.body.dataset.ready!=='true'||ev.target.closest('input,select,textarea'))return
    if(ev.key==='Escape')$('library').classList.remove('visible')
    if(ev.key===' '||ev.key==='ArrowLeft'||ev.key==='ArrowRight'){
      ev.preventDefault()
      if(ev.key===' ')play(!playing)
      else seek(Math.floor(cur)+(ev.key==='ArrowLeft'?-1:1))
    }
  })
  on('edit',()=>{
    play(false)
    closeGuide()
    $('nextMove').disabled=true
    $('save').disabled=true
    $('compare').hidden=true;$('manual').hidden=false
    editor=run.record.plan.map(p=>p.slice())
    chosen=0
    $('field').style.cursor='crosshair'
    edit()
    if(!editor.length)$('add').click()
  })
  on('add',()=>{
    editor.push([(editor.at(-1)?.[0]??-11)+21,3,selection.lane===14?9:8,9])
    chosen=editor.length-1;edit()
  })
  on('field',ev=>{
    if($('manual').hidden||!editor[chosen])return
    const p=arena.cell(ev)
    if(!p)return toast('请选择战场内的格子')
    editor[chosen].splice(2,2,...p)
    edit()
  })
  on('cancel',()=>{
    $('manual').hidden=true;$('compare').hidden=false
    $('save').disabled=false
    $('nextMove').disabled=!run.record.plan.length
    arena.mark=null;$('field').style.cursor=''
    draw()
  })
  on('apply',()=>{
    const invalid=all('#editor input').find(el=>!el.value||!el.validity.valid)
    if(invalid){
      $('invalid').textContent=invalid.classList.contains('seconds')?
        '请填写 0.50 到 24 秒之间的时刻，以 0.05 秒为一步。':'请填写整数格，横格 0～17，纵格 0～31。'
      invalid.focus()
      return
    }
    const plan=editor.map(([t,...rest])=>[Math.round(t),...rest])
    load({pick:'custom',plan})
  })
  on('save',()=>{
    const blob=new Blob([JSON.stringify(run.record)],{type:'application/json'})
    const a=document.createElement('a')
    a.download='hog26-'+selection.key+'-'+selection.form+'-'+selection.lane+'-'+(selection.hand+1)+'.json'
    a.href=URL.createObjectURL(blob)
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),1000)
    toast('已导出 '+bytes(blob.size)+' 的对局指令')
  })
  on('open',()=>$('openFile').click())
  $('openFile').onchange=ev=>{
    const file=ev.target.files[0];if(!file)return
    ev.target.value=''
    load({},false,true,file)
  }
}

async function init(){
  const res=await fetch('/data')
  data=await res.json()
  matchNavigation(data)
  selection=fromLink()
  arena=new Arena($('field'),data)
  const n=Object.values(data.rows).flat().length
  const rows=Object.values(data.rows).flat()
  $('matrixMode').hidden=!rows.some(row=>row.window)
  if($('matrixMode').hidden)
    all('[data-delay]').forEach(option=>option.remove())
  else if(!rows.some(row=>sensitive(row)&&!row.window.plan))
    document.querySelector('#filter [value="unresolved"]').remove()
  $('info').textContent='·  RoyaleSim '+data.engine+'　/　'+n.toLocaleString('en-US')+' 组场景'
  $('capacity').textContent=Object.keys(data.cards).length+' 张牌 · '+Object.keys(data.rows).length+' 种形态 · 对局库'+
    (data.windowBytes?'含延时表 ':' ')+bytes(data.bytes+(data.windowBytes||0))
  $('hands').innerHTML=data.hands.map((_,i)=>'<button data-hand="'+i+'">'+(i+1)+'</button>').join('')
  selectList()
  handlers()
  requestAnimationFrame(animate)
  setInterval(()=>fetch('/pulse').catch(()=>{}),120000)
  const incoming=takeMatch()
  if(incoming)await load({},false,true,new Blob([JSON.stringify(incoming)]))
  else await load()
}
init().catch(err=>{
  $('busy').textContent='本机数据加载失败，请用「速猪全卡复盘.cmd」打开。'
  console.error(err)
})
