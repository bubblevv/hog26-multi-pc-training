// The Android window is the only battle surface. This panel sends playback
// commands and displays the client's own clock, hand, elixir and tower readings.
export function createClient({el,node,image,seconds,info,fetchJson,updateFrame,position,issue}){
  const path='/matches/client'
  // Keep test reopens, seat changes and file imports in the same window mode.
  const background=new URLSearchParams(location.search).get('background')==='1'
  const panel=node('div','')
  panel.id='clientPanel'
  panel.innerHTML=`
    <div class="clientHeading">
      <small>MuMu · Hog26-Render-15</small>
      <h2 id="clientStatus" role="status"></h2>
      <p id="clientHint"></p>
    </div>
    <div id="clientTowers">
      <small></small><small>左塔</small><small>国王塔</small><small>右塔</small><small>圣水</small>
      <span>速猪</span><b></b><b></b><b></b><b></b>
      <span>陪练</span><b></b><b></b><b></b><b></b>
    </div>
    <div id="clientJumps" class="row"></div>
    <div class="row"><button id="clientShow" class="accent">显示游戏窗口</button>
      <button id="clientClose">结束播放</button></div>`
  el('field').after(panel)
  const towers=el('clientTowers')
  const cells=Array.from(towers.querySelectorAll('b'))
  const status=el('clientStatus'),hint=el('clientHint')
  const rate=()=>Number(el('rate').value)
  let session,run,guide,timer,state,t=0,playing=false,drag=false,handKey='',lastPosition=''
  let controls=Promise.resolve(),version=0
  let preload,finishPause
  const tap=(tick,side)=>run.events.find(e=>e.t===tick&&e.side===side)??run.events.findLast(e=>e.t===tick)
  function discard(token,park=false){
    const op=park&&info.duels.warmSeconds?'park':'close'
    if(token)navigator.sendBeacon(path,new Blob([JSON.stringify({op,session:token})],{type:'application/json'}))
  }
  function release(park=false){
    if(preload)discard(clearPreload(),park)
    discard(session,park)
    session=null;playing=false;clearTimeout(timer);version++
    finishPause?.()
  }
  // Preparing a scene is opt-in. Keep the instruction viewer independent of
  // the client clock, including while the game seeks to the selected tick.
  function prepLabel(label='快速复盘 · 出牌落点',button='提前载入'){
    el('reviewLabel').textContent=label
    el('prepareNative').textContent=button
  }
  function clearPreload(park=false){
    clearTimeout(preload.timer)
    preload.park=park
    const token=preload.session
    preload=null
    prepLabel()
    return token
  }
  function reviewing(next){
    // A new seat needs a different scene. Stop the old seek but let the
    // worker keep its connection for the next explicit preload or play.
    if(preload&&(next.record.seat!==preload.seat||next.match.checksum!==preload.checksum))
      discard(clearPreload(true),true)
  }
  function prepare(which,seat,tick,checksum){
    if(preload){discard(clearPreload());return}
    const task=preload={seat,checksum}
    const target=(seat?'换边':'原席')+' '+seconds(tick)
    issue()
    prepLabel('正在启动 · '+target,'取消载入')
    const failure=error=>{
      if(preload!==task)return
      discard(clearPreload())
      issue(error.message)
    }
    function progress(reply){
      if(preload!==task)return
      if(reply.error||reply.phase==='closed')throw Error(reply.error||'提前载入已停止')
      if((reply.phase==='paused'||reply.phase==='ended')&&reply.frame?.tick===tick){
        prepLabel('已就绪 · '+target,'释放游戏')
        task.timer=setTimeout(()=>{
          if(preload===task)discard(clearPreload())
        },info.duels.warmSeconds*1000)
        return
      }
      if(reply.phase==='loading')prepLabel('正在载入 · '+target,'取消载入')
      if(reply.phase==='seeking')prepLabel('正在定位 · '+target,'取消载入')
      task.timer=setTimeout(()=>fetchJson(path,{op:'status',session:task.session})
        .then(progress).catch(failure),500)
    }
    controls=controls.then(async()=>{
      if(preload!==task)return
      const reply=await fetchJson(path,{op:'open',...which,seat,tick,playing:false,background:true,rate:rate()})
      if(preload!==task){discard(reply.session,task.park);return}
      task.session=reply.session
      if(reply.run.match.checksum!==checksum)throw Error('对局文件已更新，请重新选择对局。')
      progress(reply)
    }).catch(failure)
  }
  window.addEventListener('pagehide',()=>release(true))
  window.addEventListener('pageshow',e=>{if(e.persisted&&run)stopped('本页已恢复，点播放重新打开客户端。')})
  function stopped(message){
    release()
    status.textContent='客户端已停止'
    document.body.dataset.client='closed'
    hint.textContent=message
    el('play').textContent='播放'
    el('clientClose').disabled=true
    el('clientShow').textContent='打开游戏窗口'
    position(t,false)
  }
  function fail(error){
    stopped(error.message)
    issue(error.message)
  }
  function buttons(){
    el('play').textContent=playing?'暂停':t===run.clear?'重播':'播放'
  }
  function track(tick){
    el('clock').textContent=seconds(tick)+' / '+seconds(run.clear)
    el('seek').value=tick
  }
  function display(data){
    if(data.error)throw Error(data.error)
    const {frame:f,phase,target}=data
    state=data
    playing=data.playing
    t=target??f?.tick??0
    document.body.dataset.client=phase
    const where=run.record.seat?'下方':'上方'
    const labels={starting:'正在启动离线实例',retrying:'正在重新打开游戏',loading:'正在载入游戏战场',seeking:'正在定位到 '+seconds(t),
      playing:'游戏正在播放',paused:'游戏已暂停',ended:run.match.lesson?'专项已核对':'终局已核对'}
    status.textContent=labels[phase]
    hint.textContent=phase==='retrying'?'游戏载入时连接中断，正在用同一份存档重试一次。':
      phase==='starting'||phase==='loading'?'首次启动需要一些时间，游戏画面会在独立窗口打开。':
      phase==='seeking'?'游戏正在快进，当前 '+seconds(f.tick):
      phase==='ended'&&run.match.lesson?'本波结束 · 塔损 '+run.full.losses[run.record.seat]+' · 打塔 '+run.full.gains[run.record.seat]:
      phase==='ended'?'速猪 '+f.crowns.join(' ∶ ')+' 陪练 · 速猪'+['胜','负','平'][f.winner]:
      '在 MuMu 窗口观看，速猪在'+where+'。'
    if(!drag)track(t)
    buttons()
    if(f){
      const values=[f.hp[1],f.hp[0],f.hp[2],(f.raw[0]/10000).toFixed(4),
                    f.hp[4],f.hp[3],f.hp[5],(f.raw[1]/10000).toFixed(4)]
      cells.forEach((c,i)=>{c.textContent=values[i]})
      towers.dataset.tick=String(f.tick)
      el('elixir').textContent=(f.raw[0]/10000).toFixed(2)+' 费'
      const key=f.hand.join(',')+'_'+f.draw
      if(key!==handKey){
        handKey=key
        el('hand').replaceChildren(...f.hand.map(i=>image(info.deck[i])))
        el('draw').replaceChildren('下一张',image(info.deck[f.draw]))
      }
      updateFrame(run,f.tick,f)
    }
    const pos=playing?'play':t+'-'+guide?.side
    if(pos!==lastPosition&&!drag){
      lastPosition=pos
      position(t,playing)
    }
    if(phase==='paused'||phase==='ended')finishPause?.()
  }
  // A running advance may finish after the last poll. Even a one-tick
  // rewind would reload the whole scene on return from the command list.
  function reviewTick(){
    if(!session||state?.phase!=='playing'||document.body.dataset.client==='seeking')return t
    return new Promise(resolve=>{
      // The list stays available if the game stops responding.
      const timeout=setTimeout(done,1200)
      function done(){
        clearTimeout(timeout)
        if(finishPause===done)finishPause=null
        resolve(t)
      }
      finishPause=done
    })
  }
  function poll(delay){
    clearTimeout(timer)
    if(!session)return
    const id=session,v=version
    timer=setTimeout(async()=>{
      try{
        const reply=await fetchJson(path,{op:'status',session:id})
        if(id!==session||version!==v)return
        display(reply)
        poll()
      }catch(error){if(id===session&&version===v)fail(error)}
    },delay??(state.phase==='paused'||state.phase==='ended'?1300:250))
  }
  function send(options,op='set'){
    const id=session, v=++version
    clearTimeout(timer)
    controls=controls.then(async()=>{
      if(!id||id!==session)return
      try{
        const reply=await fetchJson(path,{op,session:id,...options})
        if(id!==session||version!==v)return
        if(reply.error)throw Error(reply.error)
        poll(80)
      }catch(error){if(id===session&&version===v)fail(error)}
    })
  }
  function attach(reply,focus){
    clearTimeout(timer);version++
    session=reply.session
    run=reply.run;handKey='';lastPosition='';drag=false
    guide=reply.playing?null:tap(reply.target,focus)
    document.body.classList.add('game-client')
    el('clientClose').disabled=false
    el('clientShow').textContent='显示游戏窗口'
    el('seek').max=run.clear
    for(const id of ['hand','draw','elixir','liveScore'])el(id).replaceChildren()
    delete towers.dataset.tick
    cells.forEach(c=>{c.textContent='—'})
    jumps(el('clientJumps'),run,seek,node,seconds)
    display(reply);poll()
  }
  function open(which,seat,tick,auto,reload=false){
    // Stop polling the old session before replacing it. Preserve the current
    // game if an imported file fails validation. Rapid selections stay ordered.
    const request={op:'open',...which,seat,tick,playing:auto,rate:rate()}
    if(background)request.background=true
    if(reload&&auto&&info.duels.resumePlayback)request.resume=true
    const pending=controls.then(async()=>{
      clearTimeout(timer)
      const id=session
      // Reopen with the same window mode so the server can retain the loaded
      // scene, even if the player changed the target during startup.
      const prepared=preload
      if(prepared)request.background=true
      try{
        const reply=await fetchJson(path,request)
        if(prepared){
          if(preload===prepared)clearPreload()
          // Only a deliberate click on native play may expose a preloaded game.
          if(!background){
            try{await fetchJson(path,{op:'show',session:reply.session})}
            catch(error){discard(reply.session);throw error}
          }
        }
        return reply
      }
      catch(error){if(id&&session===id)poll();throw error}
    })
    controls=pending.then(()=>{},()=>{})
    return pending
  }
  async function beforeDuel(){
    await controls
    if(preload){
      const token=clearPreload()
      await fetchJson(path,{op:'close',session:token,wait:true})
    }
    const id=session
    if(!id)return
    session=null
    stopped('新建对局期间已释放游戏窗口。')
    await fetchJson(path,{op:'close',session:id,wait:true})
  }
  async function reopen(tick,auto){
    const prev=run,v=++version
    if(!prev)return
    try{
      const reply=await open({match:prev.match},prev.record.seat,tick,auto)
      if(run!==prev||version!==v){discard(reply.session);return}
      issue();attach(reply,guide?.side)
    }catch(error){if(version===v)fail(error)}
  }
  function seek(tick,event=null,auto=false){
    drag=false;t=Math.min(run.clear,Math.max(0,tick));guide=event
    playing=auto
    track(t);buttons();position(t,playing)
    // The slider shows the requested tick immediately. Tower and elixir
    // readings still belong to the last confirmed game tick until the reply.
    document.body.dataset.client='seeking'
    status.textContent='正在定位到 '+seconds(t)
    hint.textContent=state?.frame?'当前读数来自 '+seconds(state.frame.tick):'正在等待游戏返回战斗状态。'
    if(!session)return reopen(t,playing)
    send({tick:t,playing,rate:rate()})
  }
  function pause(){
    if(!session||!playing)return
    playing=false;buttons();send({playing:false})
  }
  el('clientClose').onclick=()=>stopped('要继续看这局，点播放即可从当前位置重新打开。')
  el('clientShow').onclick=()=>session?send({},'show'):reopen(t,false)
  return {
    open,attach,discard,seek,pause,beforeDuel,prepare,reviewing,reviewTick,
    detach(park=false){
      release(park);run=null
      document.body.classList.remove('game-client')
      delete document.body.dataset.client
    },
    toggle(){
      if(playing)return pause()
      guide=null
      if(!session||t===run.clear)return seek(t===run.clear?0:t,null,true)
      playing=true;buttons();send({playing:true})
    },
    restart:()=>seek(0,null,true),
    speed:()=>{if(session)send({rate:rate()})},
    preview(tick){drag=true;track(tick)},
    get time(){return t},get running(){return playing},get guide(){return guide}
  }
}

function jumps(box,run,seek,node,seconds){
  box.replaceChildren()
  if(run.match.lesson){
    const n=run.match.lesson.response
    const series=run.match.lesson.title.startsWith('两波选招')
    for(const [i,e] of run.events.entries()){
      if(!series&&i<n-1)continue
      const label=series?(i===0?'首波来袭':i<n-1?'首波第'+i+'手':i===n-1?'飞桶出现':'补防第'+(i-n+1)+'手'):
        (i===n-1?'敌方出牌':'第'+(i-n+1)+'手')
      const b=node('button',label+' · '+seconds(e.t))
      b.onclick=()=>seek(e.t,e)
      box.append(b)
    }
    return
  }
  const bridge=run.match.bridge
  const marks=bridge?[['ice-golem','冰人'],['skeletons','小骷髅']]:[['hog-rider','首次下猪'],['cannon','首次架炮']]
  marks.sort(([a],[b])=>run.events.findIndex(e=>!e.side&&e.key===a)-run.events.findIndex(e=>!e.side&&e.key===b))
  for(const [key,label] of marks){
    const event=run.events.find(e=>!e.side&&e.key===key)
    if(!event)continue
    const b=node('button',label+' · '+seconds(event.t))
    b.onclick=()=>seek(event.t,event)
    box.append(b)
  }
  if(bridge){
    const b=node('button','首波结束 · '+seconds(bridge.until))
    b.onclick=()=>seek(bridge.until)
    box.append(b)
  }
}

// The local timeline displays recorded taps, never invented movement or resources.
export function createReview({el,node,image,seconds,info,updateFrame,position,playNative,prepareNative}){
  const panel=node('div','')
  panel.id='reviewPanel'
  panel.innerHTML=`
    <div id="reviewHead"><span id="reviewLabel" role="status">快速复盘 · 出牌落点</span>
      <button id="prepareNative" hidden>提前载入</button>
      <button id="startNative" class="accent">从这里原生播放</button></div>
    <div id="reviewBody">
      <div id="tapGrid" role="img" aria-label="速猪视角的 18 × 32 格出牌落点">
        <div class="river"></div>
        <span class="north">陪练</span><span class="south">速猪</span>
        <div id="tapMarks"></div>
      </div>
      <div id="tapInfo">
        <small id="tapIndex"></small>
        <b id="tapName"></b>
        <span id="tapDetail"></span>
        <div class="row"><button id="prevTap">上一手</button><button id="nextTap">下一手</button></div>
        <div id="tapResult"></div>
      </div>
    </div>
    <div id="reviewJumps" class="row"></div>`
  el('field').after(panel)
  let run,t=0,guide=null,playing=false,frame=0,last=0,fraction=0,shown=-2
  const trigger=()=>{if(run)playNative()}
  el('startNative').onclick=trigger
  if(info.duels.warmSeconds){
    el('prepareNative').hidden=false
    el('prepareNative').title='在后台准备当前位置的游戏画面。就绪后保留 '+info.duels.warmSeconds+' 秒。'
    el('prepareNative').onclick=()=>{if(run)prepareNative()}
  }
  const target=(tick,side)=>run.events.find(e=>e.t===tick&&e.side===side)??run.events.findLast(e=>e.t===tick)
  function label(){
    el('play').textContent=playing?'暂停':t===run.clear?'重播':'播放'
    el('play').title='按存档时间依次显示出牌'
  }
  function highlight(index){
    if(index===shown)return
    shown=index
    const event=run.events[index]
    el('prevTap').disabled=index<=0
    el('nextTap').disabled=index>=run.events.length-1
    el('tapIndex').textContent=event?'第 '+(index+1)+' / '+run.events.length+' 手 · '+seconds(event.t):'开局 · 共 '+run.events.length+' 手'
    el('tapName').textContent=event?(event.side?'陪练 · ':'速猪 · ')+info.cards[event.key].zh:'等待第一手'
    el('tapName').className=event?.side?'red':''
    el('tapDetail').textContent=event?'落点 ('+event.tap.join(', ')+') · '+info.cards[event.key].cost+' 费':'第一手在 '+seconds(run.events[0].t)
    const marks=el('tapMarks')
    marks.replaceChildren()
    // Keep the recent context. A double tap on one cell shows the latest number.
    for(let i=Math.max(0,index-2);i<=index;i++){
      const e=run.events[i],mark=node('span',String(i+1),'tapMark'+(e.side?' red':'')+(index===i?' current':''))
      mark.style.left=(e.tap[0]+.5)*100/18+'%'
      mark.style.bottom=(e.tap[1]+.5)*100/32+'%'
      marks.append(mark)
    }
  }
  function draw(tick,focus=null){
    t=Math.min(run.clear,Math.max(0,tick));guide=focus
    el('seek').value=t
    el('clock').textContent=seconds(t)+' / '+seconds(run.clear)
    highlight(guide?run.events.indexOf(guide):run.events.findLastIndex(e=>e.t<=t))
    updateFrame(run,t,null)
  }
  function pause(){
    cancelAnimationFrame(frame)
    if(!playing)return
    playing=false;label();position(t,false)
  }
  function animate(now){
    if(!playing)return
    fraction+=Math.min(now-last,250)*Number(el('rate').value)/50
    last=now
    if(fraction>=1){
      draw(t+Math.floor(fraction))
      fraction%=1
    }
    if(t>=run.clear)pause()
    else frame=requestAnimationFrame(animate)
  }
  function seek(tick,focus=null,auto=false){
    cancelAnimationFrame(frame)
    draw(tick,focus)
    playing=auto&&t<run.clear
    label();position(t,playing)
    if(playing){
      last=performance.now();fraction=0
      frame=requestAnimationFrame(animate)
    }
  }
  function step(delta){
    const e=run.events[shown+delta]
    if(e)seek(e.t,e)
  }
  el('prevTap').onclick=()=>step(-1)
  el('nextTap').onclick=()=>step(1)
  return {
    attach(data,tick,focus,auto){
      run=data;shown=-2
      document.body.classList.add('quick-review')
      el('seek').max=run.clear
      const pair=run.match,game=pair.games[run.record.seat],hp=game.hp
      const result=el('tapResult')
      result.replaceChildren()
      if(game.wave){
        result.append(node('small','前 30 秒 · 速猪视角'),node('b','塔损 '+game.wave[0]+' · 反打 '+game.wave[1]))
      }
      result.append(node('small',(pair.lesson?'本波结束':'终局')+'塔血 · 左 / 王 / 右'),
        node('span','我 '+[hp[1],hp[0],hp[2]].join(' / ')),
        node('span','敌 '+[hp[4],hp[3],hp[5]].join(' / ')))
      el('elixir').textContent='速猪起手'
      el('hand').replaceChildren(...pair.order[0].slice(0,4).map(i=>image(info.deck[i])))
      el('draw').replaceChildren('下一张',image(info.deck[pair.order[0][4]]))
      jumps(el('reviewJumps'),run,seek,node,seconds)
      seek(tick,target(tick,focus),auto)
    },
    detach(){
      playing=false;cancelAnimationFrame(frame)
      document.body.classList.remove('quick-review')
      el('play').title=''
      run=null
    },
    pause,seek,
    preview(tick){pause();draw(tick)},
    toggle(){if(playing)pause();else seek(t===run.clear?0:t,null,true)},
    restart:()=>seek(0,null,true),
    speed(){},
    get time(){return t},get running(){return playing},get guide(){return guide}
  }
}
