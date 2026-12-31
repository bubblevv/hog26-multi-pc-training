import {downloadMatch,takeMatch,transferMatch} from './arena.js'

// Curated replays. These examples do not count as new evaluation deals.
// The seed suffix identifies the published batch, not a success criterion.
const exam=[
  ['series-1-recheck',60,1],['series-1-recheck',82],['series-1-recheck',3],
  ['series-1-recheck',3,1],['series-6',43],['block'],['no-cannon'],['pull-hog'],
  ['king-loon-center',20],['king-dragon-chain',20],['king-barrel',10],['king'],['cracker'],['pekka'],['lumber'],['hunter'],['yard'],
  ['drill-save',10],['drill-deep-save',10,1],['drill'],
  ['pressure-0',70],['push-tech',60,1],['rotate',60],['musk-snipe'],
  ['log-push'],['fire-push'],['convert'],['golem'],['lava'],['mini'],['skelbar'],
  ['rg-22'],['balloon-bats'],['no-log'],['double-lane'],['cluster'],
  ['finish',48],['finish',49],['finish',50],['finish',51]
]
function handRows(rows){
  return rows.filter(r=>/^full-native-16-skill-hand-[a-z]+-recheck-\d{10}$/.test(r.id))
    .sort((a,b)=>a.seed-b.seed)
}
function examRows(rows){
  const lookup=new Map()
  for(const r of rows){
    const key=r.id.match(/^full-native-16-skill-(.+)-(\d{10})$/)?.[1]
    if(key)lookup.set(key+'/'+(r.seed%10000),r)
  }
  const fixed=exam.map(([key,batch=40,right=0])=>
    lookup.get(key+'/'+(1000*right+200+batch))).filter(Boolean)
  return [...fixed.slice(0,5),...handRows(rows),...fixed.slice(5)]
}

// One library for saved battle instructions. Rendering and playback are shared
// with the opening viewer. No scenario-specific branches or generated pages.
export async function init({el,node,image,seconds,mana,fetchJson,setup,button,name,icon}){
  document.body.classList.add('matches')
  document.title='2.6 速猪 · 对战平台'
  el('pageName').textContent='对战平台'
  el('matchLink').href='/opening.html'
  el('matchLink').textContent='开局复盘'
  document.querySelector('.status').replaceChildren(node('span','','dot'),'本机推演 · 同起手换边')
  el('saveMatch').hidden=el('importMatch').hidden=false
  el('notice').textContent='正在读取对局库…'
  el('pick').innerHTML=`
    <div class="row"><h2>对局库</h2><small id="total"></small><button id="skillMode" aria-pressed="false" hidden>专项</button><button id="refresh">刷新</button></div>
    <input id="findMatch" type="search" aria-label="搜索对局" placeholder="搜名称、卡牌或种子">
    <select id="group" aria-label="切换对局分组"></select>
    <div class="row"><button id="prior">上一局</button><small id="ordinal"></small><button id="next">下一局</button></div>
    <div id="libraryError" role="alert" hidden></div>
    <div id="games"></div>
    <div id="pages" class="row" hidden><button id="prevPage">上页</button><small id="pageCount"></small><button id="nextPage">下页</button></div>`
  el('summary').insertAdjacentHTML('afterend',`<div class="row" id="jumps">
    <button id="restart">从头播放</button><button id="firstHit">首次掉血</button>
    <button id="firstBypass" hidden>炮在场时首锤</button>
    <button id="compareLesson" hidden>对照不补牌</button>
    <button id="comparePrior" hidden>看旧错题</button>
    <button id="compareDraw" hidden>换第六张</button>
    <label><input id="onlyDefense" type="checkbox" checked>清场暂停</label></div>`)
  el('routes').querySelectorAll('button').forEach(b=>b.remove())
  el('details').hidden=true
  const params=new URLSearchParams(location.search)
  const background=params.get('background')==='1'
  // Earlier servers ignore this query and return the complete catalogue.
  const info=await fetchJson('/player-data?matches=1')
  // The v4 server reads this shared script from disk but only understands legacy games.
  const legacyPlayer=location.origin==='http://127.0.0.1:8775'&&info.duels?.renderer&&
    info.duels.native&&info.duels.nativeLevel==null
  const level16Root='http://127.0.0.1:8776/matches'+(background?'?background=1':'')
  if(legacyPlayer&&!params.has('import')&&(!params.has('id')||params.get('id').startsWith('full-native-16-'))){
    const target=new URL(level16Root)
    for(const key of ['id','seat','tick','focus','play','quick','collection'])if(params.has(key))
      target.searchParams.set(key,params.get(key))
    location.replace(target)
    return
  }
  const preview=setup(info,updateFrame,position)
  let player=preview
  const adapters=info.duels?.renderer?await import('./client.js'):null
  const shared={el,node,image,seconds,info,fetchJson,updateFrame,position,issue}
  const client=adapters?.createClient(shared)
  let quick=params.get('quick')==='1'||(!background&&!params.has('id')&&!params.has('play')&&!params.has('quick'))
  const review=adapters?.createReview({...shared,playNative:()=>changeMode(false),
    prepareNative:()=>{
      if(player===review&&document.body.dataset.ready==='true')client.prepare(selected,seat,player.time,run.match.checksum)
    }})
  const quickMode=node('button','快速复盘')
  quickMode.id='quickMode'
  quickMode.hidden=true
  el('jumps').append(quickMode)
  quickMode.onclick=()=>changeMode(true)
  function changeMode(useReview){
    if(!run?.client||document.body.dataset.ready!=='true')return
    load(selected,'full',seat,!useReview&&player.time<run.clear,player.time,player.guide?.side,useReview)
  }
  const pre=el('routes').firstElementChild
  const search=el('findMatch'),group=el('group')
  const skillMode=el('skillMode'),compare=el('compareLesson')
  const pcCourses=[['pc','电脑验收 · 全部'],['pc-guide','电脑验收 · 攻略 68 题'],
    ['pc-misses','电脑验收 · 攻略错题'],['pc-drill','电脑验收 · 钻机接桶'],
    ['pc-lanes','电脑验收 · 看塔血选路'],['pc-relay','电脑验收 · 护枪后再防'],
    ['pc-escort','电脑验收 · 护猪后接桶'],['pc-icehog','电脑验收 · 冰猪与飞桶'],
    ['pc-horde','电脑验收 · 亡灵大军拉扯'],['pc-tower','电脑验收 · 公主塔忙时接桶'],
    ['pc-drop','电脑验收 · 飞桶落点与开王'],['pc-eighth','电脑验收 · 转到第八张'],
    ['pc-cover','电脑验收 · 护枪反打'],
    ['pc-lethal','电脑验收 · 法术收尾'],['pc-king','电脑验收 · 开王'],
    ['pc-cycle','电脑验收 · 轮转补防'],['pc-attack','电脑验收 · 绕炮与留费']]
  const collections=info.duels?.nativeLessons?[['all','全部专项'],['exam','八卡验收 · 名场面'],['block','三费挡猪 · 各落点最新一组'],
    ['branches','换第六张 · 同起手对照'],['hands','任意起手 · 换牌解围'],
    ['series','两波连续选招'],['king','开王专项'],['damage','有塔损 · 任一席'],...pcCourses]:pcCourses
  let collection=collections.some(([key])=>key===params.get('collection'))?
    params.get('collection'):''
  let lessonsOnly=!!collection
  skillMode.hidden=!info.duels?.nativeLessons
  function syncGroup(){
    skillMode.hidden=!info.duels?.nativeLessons&&!items.some(r=>r.id.startsWith('pc-'))
    if(lessonsOnly){
      group.replaceChildren(...collections.map(([key,label])=>new Option(label,key)))
      group.value=collection
    }else{
      const value=group.value
      const groups=[...new Set(items.filter(v=>!v.losses).map(v=>v.title))]
      group.replaceChildren(new Option('全部对局',''),...groups.map(s=>new Option(s,s)))
      if(groups.includes(value))group.value=value
    }
    skillMode.setAttribute('aria-pressed',String(lessonsOnly))
    skillMode.classList.toggle('active',lessonsOnly)
    skillMode.textContent=lessonsOnly?'全部':'专项'
  }
  skillMode.onclick=()=>{
    lessonsOnly=!lessonsOnly
    collection=lessonsOnly?collections[0][0]:''
    group.value='';search.value=''
    syncGroup()
    list(true)
    if(lessonsOnly&&filtered.length)load({id:filtered[0].id},undefined,seat,false,0,undefined,true)
  }
  let items=[],filtered=[],selected,run,seat=0,ticket=0,listVersion=0,controller
  let previousTick=-1,originHp=0,hitList=[],listErrors=[],phase='',highlight=-1,positionTimer
  const verdict=i=>['胜','负','平'][i]
  const engineLabel=key=>key==='native'?(client?'游戏客户端 15.535.13':'旧版原生结算 · 网页示意'):'RoyaleSim 0.1.76'
  const routeTitle=el('routes').previousElementSibling
  const oldTitle=routeTitle.innerHTML
  if(info.duels){
    el('pick').firstElementChild.insertAdjacentHTML('beforeend','<button id="newDuel" class="accent">新建整局</button>')
    document.body.insertAdjacentHTML('beforeend',`
      <dialog id="duelDialog" aria-labelledby="duelTitle">
        <form id="duelForm">
          <h2 id="duelTitle">速猪整局对战</h2>
          <label>对战引擎<select id="duelEngine">
            <option value="native">原生 15.535.13 · MuMu</option>
            <option value="royalesim">RoyaleSim 0.1.76 · 电脑</option>
          </select></label>
          <label>陪练<select id="duelEnemy">
            <option value="royal-giant">皇家巨人</option><option value="giant">巨人</option>
            <option value="graveyard">墓园</option><option value="mirror">速猪镜像</option>
          </select></label>
          <label>起手种子<input id="duelSeed" type="number" min="0" max="2147483647" step="1" placeholder="留空自动选择"></label>
          <p id="duelNote"></p>
          <p>双方保留各自的起手和队列换边打两局。复算一致后，指令会自动存入对局库。</p>
          <div class="row"><button id="cancelDuel" type="button">取消</button><button class="accent" type="submit">开始对战</button></div>
        </form>
      </dialog>`)
    const engine=el('duelEngine'),dialog=el('duelDialog')
    const enemy=el('duelEnemy')
    if(info.duels.nativeLevel===16&&info.duels.native){
      enemy.add(new Option('左桥野猪 · 冰人＋小骷髅','bridge-left'))
      enemy.add(new Option('右桥野猪 · 冰人＋小骷髅','bridge-right'))
    }
    engine.options[0].disabled=!info.duels.native
    engine.value=info.duels.native?'native':'royalesim'
    engine.onchange=enemy.onchange=()=>{
      for(const option of enemy.options)if(option.value.startsWith('bridge-'))
        option.disabled=engine.value!=='native'
      if(enemy.selectedOptions[0]?.disabled)enemy.value='mirror'
      el('duelNote').textContent=engine.value==='native'?
      (info.duels.nativeLevel===16?'双方卡牌、国王塔和公主塔均为 16 级。':'')+
      (enemy.value.startsWith('bridge-')?'前 30 秒固定单猪和三费防守，随后双方策略接手。':'使用基础形态和原生策略，首次启动及逐刻复核需要几分钟。')+
      (client?(quick?'完成后先看出牌，可再选原生播放。':'完成后在独立的 MuMu 窗口播放游戏画面。'):'当前入口只提供网页示意。'):
      '双方 16 级。速猪使用精英火枪手、觉醒加农炮和觉醒骷髅兵。'+
      (info.duels.native?'':'使用原生引擎请双击「速猪原生对战.cmd」。')}
    engine.onchange()
    el('newDuel').onclick=()=>{
      player.pause()
      if(legacyPlayer){location.assign(level16Root);return}
      engine.onchange()
      dialog.showModal()
    }
    el('cancelDuel').onclick=()=>dialog.close()
    el('duelForm').onsubmit=async event=>{
      event.preventDefault()
      const field=el('duelSeed')
      const seed=field.value===''?Math.floor(Math.random()*2147483648):field.valueAsNumber
      const request={engine:engine.value,opponent:el('duelEnemy').value,seed}
      dialog.close()
      const id=++ticket
      controller?.abort()
      el('newDuel').disabled=true
      const end=busy('正在对战并复核两席 · '+seed,engine.value==='native',id)
      try{
        if(request.engine==='native'&&run?.client)await client.beforeDuel()
        if(id!==ticket)return
        const data=await fetchJson('/matches/new',request)
        if(id!==ticket){await refresh();return}
        search.value='';group.value=''
        await refresh()
        if(id===ticket)await load({id:data.id},'full',0,!(quick&&request.engine==='native'))
      }catch(error){if(id===ticket)failure(error)}
      finally{end();el('newDuel').disabled=false}
    }
  }

  function busy(message,native,id){
    player.pause();issue()
    document.body.dataset.ready='false'
    el('notice').hidden=false;el('notice').textContent=message
    if(!native)return ()=>{}
    let done=false
    const timer=setInterval(async()=>{
      if(id!==ticket)return
      try{
        const {status}=await fetchJson('/matches/status')
        // A running older lab can repeat the phase once for every battle tick.
        if(!done&&id===ticket&&status)el('notice').textContent=message+' · '+status.replace(/^(?:复核){2,}/,'复核')
      }catch{}
    },1300)
    return ()=>{done=true;clearInterval(timer)}
  }
  function failure(error){
    issue(error.message)
    document.body.dataset.ready=String(!!run)
    el('notice').hidden=!!run
    if(!run)el('notice').textContent=error.message
  }

  function issue(message=''){
    const box=el('libraryError')
    box.textContent=[message,...listErrors].filter(Boolean).join(' · ')
    box.hidden=!box.textContent
  }
  // Link to a library entry, never to private imported instructions. Only update
  // on play, pause or seek, and coalesce live slider input while dragging.
  function position(tick,playing){
    clearTimeout(positionTimer)
    if(!run)return
    const guide=player.guide
    const write=()=>{
      const url=new URL('/matches',location.href)
      // A reload after a private import opens the first library entry. Keep
      // test mode even when there is deliberately no shareable match ID.
      if(background)url.searchParams.set('background','1')
      if(collection)url.searchParams.set('collection',collection)
      if(player===review)url.searchParams.set('quick','1')
      if(selected.id){
        url.searchParams.set('id',selected.id)
        url.searchParams.set('route',run.route)
        url.searchParams.set('seat',seat)
        if(tick)url.searchParams.set('tick',tick)
        // Both sides can play at the same tick, including the opening tick.
        if(!playing&&guide?.t===tick&&run.events.some(e=>e.t===tick&&e.side!==guide.side))
          url.searchParams.set('focus',guide.side)
        url.searchParams.set('play',playing?'1':'0')
      }
      if(location.href!==url.href)history.replaceState(null,'',url)
    }
    if(el('seek').matches(':active'))positionTimer=setTimeout(write,120)
    else write()
  }
  function updateFrame(match,t,f){
    const active=player.guide?.t===t?match.events.indexOf(player.guide):match.events.findLastIndex(e=>e.t<=t)
    if(previousTick===t&&highlight===active)return
    previousTick=t
    const loss=f?(f.startHp??originHp)-f.hp[0]-f.hp[1]-f.hp[2]:null
    const event=match.events[active],prior=match.events[active-1]
    const combo=prior&&prior.side===event.side&&event.t-prior.t<=2
    const cue=event&&t-event.t<16?(event.side?'敌方 ':'我方 ')+
      (combo?name(prior.key)+' → ':'')+name(event.key):''
    const cleared=t>=match.clear
    const wave=match.match?.bridge
    const msg=match.match?.lesson?(cleared?'本波结束 · 打塔 '+match.full.gains[seat]:cue||'专项练习'):
      match.full?(cleared?'终局 · '+verdict(match.full.winners[seat]):
      wave&&t===wave.until?'首波结束 · 反打 '+match.match.games[seat].wave[1]:
      cue||(wave&&t<wave.until?'桥头防守与反打':'整局对战')):
      cleared&&t===match.clear?'防守结束':cue||(cleared?'反打阶段':'防守中')
    const v=el('liveScore')
    const text=loss==null?'':msg+'　塔损 '+loss
    if(text!==phase){
      phase=text;v.textContent=text;v.classList.toggle('damage',loss>0)
    }
    if(highlight!==active){
      const plan=el('plan'),b=plan.children[active]
      plan.children[highlight]?.classList.remove('active')
      b?.classList.add('active')
      if(b&&match.full)plan.scrollTop=b.offsetTop-plan.clientHeight/2+b.offsetHeight/2
      highlight=active
    }
  }
  function modelLabel(id){
    if(/^full-native-16-bridge-.*-model-/.test(id))return '专项选招 · '
    if(/^full-native-16-bridge-.*-clean$/.test(id))return '首波零损 · '
    const [,hash,hold]=id?.match(/^full-native-16-.*-distill-([0-9a-f]{12})(?:-hold(\d+)s)?$/)??[]
    const reserve=/^full-native-16-royal-giant-\d+-reserve(?:-|$)/.test(id)
    const model=hold?'干预等'+hold+'秒 · '+hash.slice(0,6)+' · ':hash?'蒸馏 '+hash.slice(0,6)+' · ':''
    return (reserve?'留费陪练 · ':'')+model
  }
  function lessonRows(){
    if(collection.startsWith('pc')){
      const prefix=collection==='pc-cycle'?/^pc-(draw|cycle|timing|repair|windows)-/:
        collection==='pc-guide'?/^pc-guide-/:
        collection==='pc-misses'?/^pc-guide-miss-/:
        collection==='pc-drill'?/^pc-drill-/:
        collection==='pc-lanes'?/^pc-lanes-/:
        collection==='pc-relay'?/^pc-relay-/:
        collection==='pc-escort'?/^pc-escort-/:
        collection==='pc-icehog'?/^pc-icehog-/:
        collection==='pc-horde'?/^pc-horde-/:
        collection==='pc-tower'?/^pc-tower-/:
        collection==='pc-drop'?/^pc-drop-/:
        collection==='pc-eighth'?/^pc-eighth-/:
        collection==='pc-cover'?/^pc-cover-/:
        collection==='pc-lethal'?/^pc-lethal-/:
        collection==='pc-attack'?/^pc-(push|pressure|counter)-/:
        collection==='pc-king'?/^pc-king-/:/^pc-/
      return items.filter(r=>prefix.test(r.id)&&!r.engine)
        .sort((a,b)=>a.title.localeCompare(b.title,'zh-CN')||a.seed-b.seed)
    }
    const rows=items.filter(r=>r.losses&&!r.id.endsWith('-wait'))
    if(collection==='exam')return examRows(rows)
    if(collection==='hands')return handRows(rows)
    if(collection==='branches')return handRows(rows).filter(r=>r.title.includes('换第六张'))
      .sort((a,b)=>a.title.localeCompare(b.title,'zh-CN')||a.seed-b.seed)
    if(collection==='king')return rows.filter(r=>r.title.includes('开王'))
    if(collection==='damage')return rows.filter(r=>r.losses.some(n=>n>0))
    if(collection==='series')return rows.filter(r=>r.id.includes('-skill-series-'))
    if(collection!=='block')return rows
    // Each grid cell has a permanent seed range per lane. Compare only
    // versions of that cell, never choose a row by the reported outcome.
    const latest=new Map()
    for(const r of rows){
      if(!/^full-native-16-skill-block-\d+-\d+-\d+$/.test(r.id))continue
      const cell=Math.floor(r.seed/1000)
      if(!latest.has(cell)||latest.get(cell).seed<r.seed)latest.set(cell,r)
    }
    return [...latest.values()].sort((a,b)=>a.seed-b.seed)
  }
  function list(scroll=false,page=null){
    const q=search.value.trim().toLowerCase()
    filtered=(lessonsOnly?lessonRows():items).filter(r=>(lessonsOnly||!group.value||r.title===group.value)&&
      [modelLabel(r.id)+r.title,r.id,r.seed,name(r.enemy),...r.hand.map(name)].join(' ').toLowerCase().includes(q))
    let current=lessonsOnly?selected?.id?.replace(/-wait$/,''):selected?.id
    if(lessonsOnly&&['exam','hands','branches'].includes(collection))current=current?.replace('-before-','-recheck-')
    const pos=filtered.findIndex(item=>item.id===current)
    el('total').textContent=lessonsOnly?filtered.length+' 题':items.length+' 局'
    el('ordinal').textContent=(pos<0?'–':pos+1)+' / '+filtered.length
    el('prior').disabled=pos<=0
    el('next').disabled=pos+1>=filtered.length
    el('prior').onclick=()=>load({id:filtered[pos-1].id},undefined,seat)
    el('next').onclick=()=>load({id:filtered[pos+1].id},undefined,seat)
    const games=el('games')
    const size=24,index=page??Math.floor(Math.max(0,pos)/size),start=index*size
    el('pages').hidden=filtered.length<=size
    el('prevPage').disabled=index===0
    el('nextPage').disabled=start+size>=filtered.length
    el('prevPage').onclick=()=>list(true,index-1)
    el('nextPage').onclick=()=>list(true,index+1)
    el('pageCount').textContent=(index+1)+' / '+Math.ceil(filtered.length/size)
    const nodes=filtered.slice(start,start+size).map(row=>{
      const b=button(row.id===current,()=>load({id:row.id},undefined,seat))
      const cards=node('div','','cards')
      cards.append(...row.hand.map(image))
      const result=row.loss?'最高塔损 '+row.loss:'两席零损'
      const subtitle=node('small',row.losses?'塔损 '+row.losses.join(' / ')+' · 打塔 '+row.gains.join(' / '):
        row.engine?row.seed+' · '+row.winners.map(verdict).join(' / ')+' · '+row.size+' B':
        row.seed+' · '+row.cost+' 费 · '+result)
      const title=row.engine?(row.engine==='native'?(client?'游戏':'原生结算'):'电脑')+' · '+row.title:row.title
      b.append(node('b',modelLabel(row.id)+title),cards,subtitle)
      b.title=row.hand.map(name).join('、')+(row.engine?' · '+engineLabel(row.engine):'，对手落点 ('+row.point.join(', ')+')')
      b.dataset.id=row.id
      return b
    })
    if(!nodes.length)nodes.push(node('small',items.length?'没有匹配的对局':'库中还没有对局，可以导入 JSON 文件。'))
    games.replaceChildren(...nodes)
    if(scroll){
      const active=games.querySelector('.active')
      games.scrollTop=active?.offsetTop??0
      games.scrollLeft=active?.offsetLeft??0
    }
  }
  async function refresh(fullOnly=false){
    const id=++listVersion
    try{
      const data=await fetchJson('/matches/list',fullOnly?{scope:'full'}:{})
      if(id!==listVersion)return
      items=data.items
      // Only v4 rejects the upgraded entries in the shared library. v5 still
      // reports every invalid record, including any damaged level-16 pair.
      listErrors=legacyPlayer?data.errors.filter(text=>!text.startsWith('full-native-16-')):data.errors
      if(info.duels)items.sort((a,b)=>rank(a)-rank(b))
      syncGroup()
      priorComparison()
      issue();list(true)
    }catch(error){if(id===listVersion)issue('对局库读取失败。'+error.message)}
  }
  function rank(item){
    if(item.losses)return item.id.includes('-skill-block-')?3.1:3.2
    if(!item.engine)return 4
    const order=item.engine==='native'?(info.duels.native||client?0:5):2
    // Keep the verified two-seat example first when new experiments sort before it.
    if(order===0&&item.id==='full-native-16-royal-giant-20261229')return -1
    return order+Number(item.enemy!=='royal-giant')
  }
  function jump(event){
    if(player.zoom&&(!event.tap||!player.visible(event.tap)))el('zoom').click()
    player.seek(event.t,event)
  }
  function switchSeat(side){
    const t=Math.floor(player.time)
    return load(selected,run.route,side,player.running,run.client?Math.min(t,run.match.games[side].end):t,player.guide?.side)
  }
  function restart(){
    if(run.client)return player.restart()
    player.seek(0)
    player.stop(el('onlyDefense').checked?run.clear:null)
    player.play()
  }
  function priorComparison(){
    const toggle=el('comparePrior')
    const id=selected?.id||''
    const pair=id.match(/^full-native-16-skill-.+-(recheck|before)-([0-9]{10})(-wait)?$/)
    const old=pair?.[1]==='before'
    const other=pair&&id.replace('-'+pair[1]+'-',old?'-recheck-':'-before-')
    toggle.hidden=!other||!items.some(r=>r.id===other&&r.seed===Number(pair[2]))
    toggle.textContent=old?'回到复测':id.includes('-skill-hand-')?'看旧策略':'看旧错题'
    toggle.onclick=toggle.hidden?null:()=>load({id:other},'full',seat,false,Math.floor(player.time))
  }
  function drawComparison(){
    const button=el('compareDraw'),current=items.find(r=>r.id===selected?.id)
    button.hidden=true
    button.onclick=null
    const paired=/^(pc-cycle-[a-z]+-\d+)-(a|b)$/.exec(current?.id||'')
    if(paired&&!run.full){
      const other=paired[1]+(paired[2]==='a'?'-b':'-a')
      if(!items.some(r=>r.id===other&&r.enemy===current.enemy&&
         r.hand.join(',')===current.hand.join(',')&&r.point.join(',')===current.point.join(',')))return
      button.textContent='换第七张 · '+(paired[2]==='a'?'1':'2')+'/2'
      button.hidden=false
      button.onclick=()=>load({id:other},run.route,seat,player.running,Math.floor(player.time))
      return
    }
    if(!current?.title.includes('换第六张')||!run.match.lesson)return
    // Each published triple shares the same first five cards and opponent.
    // The title includes the lane, policy version and idle/control state.
    const group=items.filter(r=>r.title===current.title&&r.enemy===current.enemy&&
      r.hand.join(',')===current.hand.join(',')).sort((a,b)=>a.seed-b.seed)
    const index=group.indexOf(current)
    if(group.length!==3||index<0)return
    button.textContent='换第六张 · '+(index+1)+'/3'
    button.hidden=false
    button.onclick=()=>load({id:group[(index+1)%3].id},'full',seat,false,Math.floor(player.time))
  }
  // In the fixed level-16 drill only the Hog deals a 507-point tower hit.
  // Ignore helper chip, the opposite tower, and hits after the Cannon is gone.
  function liveCannonHits(data,route){
    const hog=route.moves.find(([t,key])=>key==='hog-rider'&&t>=data.attack[0][0])
    if(!hog||data.level!==16||data.attack.length!==1||data.attack[0][1]!=='cannon')return null
    const tower=hog[2]<9?4:5
    const rider=info.cards['hog-rider'].id,cannon=info.cards.cannon.id
    if(rider==null||cannon==null)return null
    return run.hits.filter(([t,slot,damage])=>slot===tower&&damage===507&&t>hog[0]&&
      run.frames[t-1].units.some(u=>u[1]===0&&u[3]===rider)&&
      run.frames[t].units.some(u=>u[1]===1&&u[3]===cannon))
  }
  function details(){
    const data=run.match
    const full=run.full
    const game=full&&data.games[seat]
    priorComparison()
    drawComparison()
    compare.hidden=!(data.lesson&&selected.id?.startsWith('full-native-16-skill-'))
    if(!compare.hidden){
      compare.textContent=data.lesson.wait?'看模型解':'对照不补牌'
      const id=data.lesson.wait?selected.id.replace(/-wait$/,''):selected.id+'-wait'
      compare.onclick=()=>load({id},'full',seat,false,Math.floor(player.time))
    }
    const [tap,key,x,y]=full?[0,full.enemy]:data.attack[0]
    const route=!full&&data.routes.find(r=>r.id===run.route)
    const [lost,gained,spent]=run.actual||[]
    const bypass=el('firstBypass')
    bypass.textContent='炮在场时首锤'
    bypass.hidden=true
    bypass.onclick=null
    document.body.classList.toggle('full-battle',!!full)
    if(full&&player.zoom)el('zoom').click()
    el('clear').textContent=data.lesson?'本波结束':full?'跳到终局':'跳到清场'
    el('onlyDefense').parentElement.hidden=!!full
    document.querySelector('.status').replaceChildren(node('span','','dot'),
      run.client?engineLabel(data.engine):full?engineLabel(data.engine)+' · 逐刻复核通过':'本机推演 · 同起手换边')
    el('enemyIcon').src=icon(key,run.record.form)
    el('title').textContent=full?modelLabel(selected.id)+full.title:data.title
    el('source').textContent=(selected.id?'种子 ':'本地导入 · 种子 ')+data.seed+' · '+(full?engineLabel(data.engine):data.level+' 级')
    el('frequency').textContent=full?'两席共 '+full.size+' 字节 · '+(run.client?'本席 '+run.events.length+' 手指令':'已核对本局 '+run.frames.length+' 个时刻'):
      '敌方 '+seconds(tap)+'　'+name(key)+' ('+x+', '+y+')'
    if(full){
      routeTitle.textContent='同起手换边'
      const labels=node('small','')
      labels.append(...(data.lesson?['席位','塔损','打塔','时长']:['席位','速猪','时长','出牌']).map(v=>node('span',v)))
      el('routes').replaceChildren(labels,...data.games.map((g,i)=>{
        const b=button(i===seat,()=>switchSeat(i))
        const stats=data.lesson?[full.losses[i],full.gains[i],seconds(g.end)]:
          [verdict(g.winner),seconds(g.end),g.actions.length/4+(data.bridge?.moves.length??0)]
        b.append(...[i?'换边':'原席',...stats].map(v=>node('span',v)))
        return b
      }))
    }else{
      routeTitle.innerHTML=oldTitle
      el('routes').replaceChildren(pre,...data.routes.map(r=>{
      const b=button(r.id===run.route,()=>load(selected,r.id,seat,player.running,Math.floor(player.time)))
      const [a,b2]=r.pair
      b.append(...[r.label,a[0],b2[0],a[2]].map(v=>node('span',v)))
      b.dataset.route=r.id
      return b
      }))
    }
    if(run.client)el('summary').textContent=(seat?'换边 · 速猪在下方':'原席 · 速猪在上方')+' · 存档结果为速猪'+verdict(game.winner)
    else el('summary').replaceChildren((seat?'换边':'原席')+' · '+(full?verdict(game.winner):route.label)+' · 用 '+spent+' 费 · 塔损 ',node('b',lost))
    el('summary').classList.toggle('damage',lost>0)
    el('plan').replaceChildren(...run.events.map(event=>{
      const b=node('button','',event.side?'enemy':'own')
      b.append(image(event.key),node('b',(event.side?'敌方':'我方')+' · '+name(event.key)),
        node('span',seconds(event.t)+(event.skill?' 技能':' ('+event.tap.join(', ')+')')))
      b.onclick=()=>jump(event)
      return b
    }))
    el('details').hidden=false
    quickMode.hidden=!run.client||player===review
    el('restart').textContent=player===review?'从头看指令':'从头播放'
    el('saveMatch').disabled=false
    el('seat').textContent=seat?'回原席':'换边'
    el('liveScore').hidden=false
    previousTick=-1;phase='';highlight=-1;el('plan').scrollTop=0
    el('firstHit').hidden=!!run.client
    el('metrics').hidden=!!run.client
    if(run.client){
      originHp=2400+1512*2 // compatibility with the previous lab server
      el('explain').textContent=data.bridge?
        '前 30 秒只打这波，速猪用 3 费，己方掉 '+game.wave[0]+' 血，反打掉对方 '+game.wave[1]+' 血。随后双方策略接手。':
        '双方保留四张起手和四张后续牌。'+(player===review?'点出牌记录查看落点，或用「上一手」「下一手」逐手比较。':'点一手牌停在出牌前，点「＋」查看扣费。')
      el('scopeNote').textContent='游戏在 Hog26-Render-15 窗口播放。网页时间从可出牌时起算，游戏开场倒计时早 4.50 秒。回退时客户端会从头快进。'
      if(player===review){
        el('summary').textContent=(seat?'换边':'原席')+' · 速猪'+verdict(game.winner)+' · '+seconds(game.end)
        el('scopeNote').textContent='数字是最近三手的序号，重叠时显示最新一手。'+(info.duels.warmSeconds?
          '选好时刻点「提前载入」可边看指令边准备游戏，就绪后保留 '+info.duels.warmSeconds+' 秒。':'看单位动作或实时圣水，请点「从这里原生播放」。')
      }else if(info.duels.warmSeconds){
        el('scopeNote').textContent='在 Hog26-Render-15 观看。关页后保留 '+info.duels.warmSeconds+' 秒，点「结束播放」立即释放。后退需重新载入战场。'
      }
      if(data.lesson){
        const n=data.lesson.response
        const cost=run.events.slice(n).reduce((s,e)=>s+info.cards[e.key].cost,0)
        el('summary').textContent=(seat?'换边':'原席')+' · 本波塔损 '+full.losses[seat]+' · 打塔 '+full.gains[seat]
        const series=data.lesson.title.startsWith('两波选招')
        const prior=run.events.slice(0,n).filter(e=>!e.side).reduce((s,e)=>s+info.cards[e.key].cost,0)
        const note=series?'首波用 '+prior+' 费，飞桶亮出后'+(data.lesson.wait?'不补牌。':
          '再用 '+cost+' 费，共 '+(prior+cost)+' 费。'):
          '前 '+n+' 手为固定局面。'+(data.lesson.wait?'对照组不再出牌。':'模型再用 '+cost+' 费。')
        let evidence=''
        if(data.lesson.title.startsWith('任意起手')){
          const [next,after]=data.order[0].slice(4,6),reply=data.lesson.moves.slice(n)
          const redraw=reply.find(m=>m[2]===next)
          const second=reply.find(m=>m[2]===after)
          evidence='起手下一张是'+name(info.deck[next])+'。'
          if(redraw)evidence+='先用'+name(info.deck[reply[0][2]])+'过牌，第 '+redraw[0]+' 刻用到'+name(info.deck[next])+'。'
          if(second)evidence+='打出第一张后才看到'+name(info.deck[after])+'，第 '+second[0]+' 刻用到这张牌。'
          else if(!redraw&&reply.length)evidence+='本波只用起手牌。'
          if(data.lesson.title.includes('换第六张')&&!second&&!data.lesson.wait)
            evidence+='第六张是'+name(info.deck[after])+'，本波未用。'
        }else if(data.level===16&&data.lesson.title.includes('开王')){
          const [king,left,right]=game.hp
          const clean=king>0&&king<7728&&left===4858&&right===4858
          evidence=(clean?'两座公主塔完好，已开王。':'未达成公主塔无损开王。')+
            '国王塔掉 '+(7728-king)+' 血，公主塔合计掉 '+(9716-left-right)+' 血。'
          el('summary').classList.toggle('damage',!clean)
        }else if(data.lesson.title.includes('钻机')&&full.losses[seat]){
          evidence='已计入钻机出土伤害，本席未达成零损。'
        }
        el('explain').textContent=note+evidence+'只统计到 '+seconds(game.end)+'，不判整局胜负。'
      }
      return
    }
    hitList=run.hits.filter(([,slot,amount])=>slot<3&&amount>0)
    const first=hitList[0]
    el('firstHit').disabled=!first
    el('firstHit').onclick=()=>{if(first)player.seek(first[0])}
    el('firstHit').title=first?'定位到 '+seconds(first[0]):'本局我方没有掉血'
    const values=[[full?'终局时间':'清场时间',seconds(run.clear)],['首次掉血',first?seconds(first[0]):'无'],
      ['起始圣水',mana(run.frames[0].mana[0])],['全程打塔',gained]]
    el('metrics').replaceChildren(...values.map(([key,value])=>{
      const box=node('div','');box.append(node('small',key),node('b',value));return box
    }))
    el('explain').textContent=full?'两席保留双方的四张起手和四张队列。每席独立对战，出牌时机和结果可能不同。':data.note
    if(!full&&key==='cannon'){
      if(selected.id?.startsWith('pc-lanes-')){
        const start=data.attack[0][0]+21
        const before=run.frames[start].hp,after=run.frames.at(-1).hp
        const hog=route.moves.find(([t,k])=>t>=start&&k==='hog-rider')
        if(hog){
          const slot=hog[2]<9?4:5
          el('summary').append(' · '+(slot===4?'左':'右')+'塔 '+before[slot]+' → '+after[slot]+
            ' · 本波打塔 ',node('b',before[slot]-after[slot]))
        }
      }else el('summary').append(' · 打塔 ',node('b',gained))
      const hits=liveCannonHits(data,route)
      if(hits){
        el('summary').append(' · 炮在场时野猪命中 '+hits.length+' 次')
        if(hits.length){
          bypass.hidden=false
          bypass.onclick=()=>player.seek(hits[0][0])
        }
      }
    }
    if(!full&&selected.id?.startsWith('pc-horde-')&&data.attack.length===1&&key==='minion-horde'){
      const sign=x<9?1:-1,seen=new Set()
      let crossing=null
      for(const [tick,frame] of run.frames.entries()){
        for(const u of frame.units){
          if(u[1]!==1||u[6]<=0||(u[4]-9)*sign<=0)continue
          seen.add(u[0])
          if(crossing===null)crossing=tick
        }
      }
      el('summary').append(' · 越过中线 ',node('b',seen.size+' / 6'),' 只')
      if(crossing!==null){
        bypass.textContent='首只越线'
        bypass.hidden=false
        bypass.onclick=()=>player.seek(crossing)
      }
    }else if(!full&&selected.id?.startsWith('pc-escort-')){
      const hog=route.moves.find(([,card])=>card==='hog-rider')
      const rider=info.cards['hog-rider'].id
      const strikes=hog&&data.level===16?run.hits.filter(([t,slot,amount])=>
        slot===(hog[2]<9?4:5)&&amount===507&&t>hog[0]&&
        run.frames[t-1].units.some(u=>u[1]===0&&u[3]===rider)):[]
      el('summary').append(' · 打塔 ',node('b',gained),' · 野猪命中 '+strikes.length+' 次')
      if(strikes.length){
        bypass.textContent='野猪首锤'
        bypass.hidden=false
        bypass.onclick=()=>player.seek(strikes[0][0])
      }
    }else if(!full&&selected.id?.startsWith('pc-drill-')&&data.attack.length===2){
      // Published routes are checked against the isolated drill impact events.
      const impact=hitList.filter(([t])=>t<data.attack[1][0]).reduce((n,h)=>n+h[2],0)
      el('summary').append(' · 出土 '+impact+' · 后续 ',node('b',lost-impact))
    }else if(!full&&selected.id?.startsWith('pc-lethal-')){
      const tick=data.attack[0][0]+21
      const slot=data.attack[0][2]>8?4:5
      const before=run.frames[tick].hp[slot],after=run.frames.at(-1).hp[slot]
      el('summary').append(' · 目标塔 '+before+' → '+after+' · '+
        (after?'未拆塔':lost?'拆塔但漏防':'拆塔且零损'))
      el('summary').classList.toggle('damage',Boolean(after||lost))
    }else if(!full&&key!=='cannon'&&/^pc-(guide|cover|relay)-/.test(selected.id||'')){
      el('summary').append(' · 打塔 ',node('b',gained))
    }
    if(!full&&data.routes.some(r=>r.id==='king')&&data.title.includes('开王')){
      const [base,left,right]=run.frames[0].hp
      const [king,a,b]=run.frames.at(-1).hp
      const activated=king>0&&king<base&&left===a&&right===b
      const verdict=activated?'开王成功':king===base?'未开王':'开王未达标'
      const detail='国王塔损 '+(base-king)+' · 公主塔损 '+(left+right-a-b)
      el('summary').replaceChildren((seat?'换边':'原席')+' · '+route.label+' · '+spent+' 费 · ',node('b',verdict),' · '+detail)
      el('summary').classList.toggle('damage',!activated)
    }
    el('scopeNote').textContent=full?(data.engine==='native'?
      '旧版原生引擎负责结算，平台用共用素材呈现观测。黄圈是提交的点击格，攻击动画和法术范围示意仅供参考。':
      '16 级公主塔，启用速猪专项形态。电脑模拟的结算只适用于所示版本。'):
      'RoyaleSim '+data.engine+' · 点击出牌查看落点。换边保留双方起手、牌序、圣水和出牌时刻。塔损按完整脚本结算。'
    originHp=run.frames[0].hp.slice(0,3).reduce((a,b)=>a+b,0)
  }
  async function load(which,route,side,auto=true,tick=0,focus,preferReview=quick){
    const id=++ticket
    controller?.abort();controller=new AbortController()
    const native=(which.match||items.find(r=>r.id===which.id))?.engine==='native'||which.id?.startsWith('full-native-')
    const useClient=native&&client&&!preferReview
    const end=busy(useClient?'正在打开游戏回放…':native&&client?'正在读取指令…':native?'正在复算原生整局':'正在复算对局…',native&&!client,id)
    try{
      // The open game already supplied the verified commands for this seat.
      // busy() requested a pause. Keep the exact tick that actually stopped.
      const fromGame=preferReview&&player===client&&which===selected&&side===seat
      if(fromGame)tick=await client.reviewTick()
      const fresh=fromGame?run:useClient?null:await fetchJson('/matches/play',{...which,route,seat:side},controller.signal)
      if(id!==ticket)return
      if(fresh?.client&&preferReview){
        if(!Number.isSafeInteger(tick)||tick<0||tick>fresh.clear)throw Error('播放位置超出本席时长')
        if(player===client)client.detach(true)
        client.reviewing(fresh)
        player=review;preview.external(review)
        selected=which;run=fresh;seat=side;quick=true
        details();list(true)
        el('notice').hidden=true;document.body.dataset.ready='true'
        review.attach(run,tick,focus,auto)
        return
      }
      if(useClient||fresh?.client){
        const reload=id===1&&!!which.id&&performance.getEntriesByType('navigation')[0]?.type==='reload'
        const opened=await client.open(which,side,tick,auto,reload)
        if(id!==ticket){client.discard(opened.session);return}
        if(player===review)review.detach()
        quick=false
        player=client;preview.external(client)
        selected=which;run=opened.run;seat=side
        details();list(true)
        el('notice').hidden=true;document.body.dataset.ready='true'
        client.attach(opened,focus)
        return
      }
      const state=await preview.load(fresh)
      if(id!==ticket)return
      client?.detach()
      review?.detach()
      preview.external(null)
      player=preview
      player.attach(state);selected=which;run=fresh;seat=side
      if(id===1&&!fresh.full&&!which.match&&params.get('zoom')!=='0'&&!player.zoom)el('zoom').click()
      details();list(true)
      el('notice').hidden=true;document.body.dataset.ready='true'
      if(!el('onlyDefense').dataset.manual)
        el('onlyDefense').checked=!/^pc-(guide|cover|lethal|drill|lanes|relay)-/.test(which.id||'')
      player.stop(el('onlyDefense').checked?fresh.clear:null)
      const tap=fresh.events.find(e=>e.t===tick&&e.side===focus)??fresh.events.findLast(e=>e.t===tick&&!e.skill)
      player.seek(tick,tap??null)
      if(auto&&tick<fresh.frames.length-1)player.play()
    }catch(error){
      if(id===ticket)failure(error)
    }finally{end()}
  }
  el('refresh').onclick=()=>refresh()
  search.oninput=()=>list()
  group.onchange=()=>{
    if(lessonsOnly){
      collection=group.value
      search.value=''
      list(true)
      if(filtered.length)load({id:filtered[0].id},undefined,seat,false,0,undefined,true)
      return
    }
    list();if(filtered.length)load({id:filtered[0].id},undefined,seat)
  }
  el('seat').onclick=()=>switchSeat(1-seat)
  el('clear').onclick=()=>player.seek(run.clear)
  el('restart').onclick=restart
  el('onlyDefense').onchange=()=>{
    el('onlyDefense').dataset.manual='1'
    player.stop(el('onlyDefense').checked?run.clear:null)
  }
  el('saveMatch').onclick=()=>{
    if(document.body.dataset.ready!=='true')return
    const {engine,opponent,seed,bridge,level}=run.match
    const enemy=bridge?(bridge.moves[0][3]===1?'bridge-left':'bridge-right'):opponent
    const stem=run.full?`full-${engine}${level===16?'-16':''}-${enemy}-${seed}`:'hog26-'+seed
    downloadMatch(run.match,selected.id||stem)
  }
  el('importMatch').onclick=()=>el('matchFile').click()
  el('matchFile').onchange=async event=>{
    const file=event.target.files[0];event.target.value=''
    if(!file)return
    if(file.size>65536)return issue('请选择 64 KiB 以内的对局 JSON')
    let match
    try{match=JSON.parse(await file.text())}catch{return issue('对局 JSON 无法解析')}
    if(match?.pick==='custom'&&typeof match.version==='string'&&Array.isArray(match.plan)){
      try{await transferMatch(match,'/')}catch(error){issue(error.message)}
      return
    }
    await load({match},undefined,0)
  }
  setInterval(()=>{if(!document.hidden)fetch('/pulse').catch(()=>{})},120000)
  // The default native review need not wait for the entire single-wave library.
  // Always follow with the full list, including unavailable or damaged files.
  const initial=!lessonsOnly&&quick&&info.duels?.fullList&&!params.has('id')&&!params.has('import')
  if(initial)await refresh(true)
  const direct=client&&params.get('id')?.startsWith('full-native-')
  const listing=refresh()
  if(!direct&&!(initial&&items[0]?.engine==='native'))await listing
  const incoming=takeMatch()
  if(incoming)return load({match:incoming},undefined,0)
  const first=params.get('id')||(lessonsOnly?filtered:items)[0]?.id
  if(!first){el('notice').textContent='请导入对局或刷新对局库';return}
  const tick=Number(params.get('tick'))
  const focus=params.get('focus')
  const autoplay=quick&&client?params.get('play')==='1':params.get('play')!=='0'
  await load({id:first},params.get('route')||undefined,params.get('seat')==='1'?1:0,autoplay,
    Number.isSafeInteger(tick)&&tick>0?tick:0,focus==='0'||focus==='1'?Number(focus):undefined)
}
