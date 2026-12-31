// Run from /duel-pulse on the native lab. Only the game transport is mocked.
async page=>{
  const origin=new URL(page.url()).origin
  const link=origin+'/matches?id=full-native-16-royal-giant-20261229&quick=1&seat=1&tick=210&play=0'
  const at=id=>page.locator('#'+id)
  const click=id=>at(id).click({timeout:4000})
  const assert=(ok,m)=>{if(!ok)throw Error(m)}
  const calls=[],errors=[]
  let session=0,reply,fail=false
  const mock=async route=>{
    const req=route.request().postDataJSON()
    calls.push([req.op,req.tick,req.background,req.playing])
    if(req.op==='open'){
      if(fail)return route.fulfill({status:400,json:{error:'测试载入失败'}})
      const run=await page.evaluate(async({id,seat})=>(await fetch('/matches/play',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,seat})})).json(),req)
      reply={session:String(++session),phase:'loading',playing:req.playing,target:req.tick,run}
    }else if(req.op==='set'&&req.playing===false&&reply?.playing&&reply.frame){
      // A batch of five ticks was already running when the tab asked to pause.
      reply.playing=false
      reply.frame.tick+=5
    }else if(req.op==='status'&&reply){
      reply.phase=(reply.target??reply.frame?.tick)===reply.run.clear?'ended':reply.playing?'playing':'paused'
      reply.frame={tick:reply.target??reply.frame?.tick,hp:[7728,4368,4858,7728,4802,4858],
        startHp:17444,raw:[33400,23400],hand:[7,4,5,1],draw:2}
      reply.target=null
    }
    await route.fulfill({json:reply||{closed:true}})
  }
  const bad=e=>errors.push(String(e))
  const shortTimeout=async route=>{
    const config=await (await route.fetch()).json()
    config.duels.warmSeconds=1
    await route.fulfill({json:config})
  }
  const ready=async url=>{
    await page.goto(url)
    await page.locator('body.quick-review[data-ready="true"]').waitFor()
    await at('prepareNative').waitFor({timeout:3000})
  }
  const prepared=()=>at('prepareNative').filter({hasText:'释放'}).waitFor({timeout:4000})
  const stopped=()=>at('prepareNative').filter({hasText:'提前载入'}).waitFor({timeout:4000})
  const mode=()=>page.locator('body.game-client[data-ready="true"]').waitFor()
  await page.route('**/matches/client',mock)
  page.on('pageerror',bad)
  try{
    await ready(link+'&background=1')
    assert(!calls.length,'automatic start')
    await click('prepareNative')
    await prepared()
    assert(JSON.stringify(calls[0])==='["open",210,true,false]','wrong preload '+JSON.stringify(calls))
    await page.locator('#reviewJumps button').filter({hasText:'下猪'}).click()
    assert(await at('seek').inputValue()==='760','review blocked while loading')
    const label=await at('reviewLabel').innerText()
    assert(label.includes('换边')&&label.includes('10.50 秒'),'missing prepared seat and time '+label)
    await click('startNative')
    await mode()
    assert(calls.some(([op,t,b,p])=>op==='open'&&t===760&&b&&p),'changed target lost')
    assert(!calls.some(([op])=>op==='show'||op==='close'),'game interrupted or shown in test')
    await page.locator('body[data-client="playing"]').waitFor({timeout:4000})
    await click('quickMode')
    await page.locator('body.quick-review[data-ready="true"]').waitFor({timeout:4000})
    const pausedTick=await at('seek').inputValue()
    assert(pausedTick==='765','review used the last displayed tick instead of the paused tick '+pausedTick)
    await click('startNative')
    await mode()
    assert(calls.filter(c=>c[0]==='open').at(-1)[1]===765,'resumption would rewind the battle')
    await click('clientClose')
    await ready(link)
    await click('prepareNative')
    await prepared()
    await click('prepareNative')
    await stopped()
    fail=true
    await click('prepareNative')
    await at('libraryError').filter({hasText:'测试载入失败'}).waitFor({timeout:4000})
    await stopped()
    fail=false
    await click('prepareNative')
    await prepared()
    assert(!calls.some(([op])=>op==='show'),'foreground before play')
    assert(calls.filter(([op])=>op==='close').length===2,'cancel did not release')
    await click('startNative')
    await mode()
    assert(calls.filter(([op])=>op==='show').length===1,'normal playback did not show prepared window')
    assert(calls.every(([op,t,b])=>op!=='open'||b===true),'foreground boot')
    await click('clientClose')
    await page.route('**/player-data?matches=1',shortTimeout)
    await ready(link+'&background=1')
    await click('clear')
    await click('prepareNative')
    await prepared()
    await stopped()
    await page.waitForTimeout(100)
    assert(calls.at(-1)[0]==='close'&&calls.filter(([op])=>op==='close').length===4,
      'final position did not expire')
    await page.unroute('**/player-data?matches=1',shortTimeout)
    await ready(link+'&background=1')
    await click('prepareNative')
    await prepared()
    const paused=calls.length
    await click('seat')
    await page.waitForURL(url=>url.searchParams.get('seat')==='0')
    await stopped()
    await page.waitForTimeout(200)
    assert(JSON.stringify(calls.slice(paused).map(c=>c[0]))==='["park"]','seat left a stale preload '+JSON.stringify(calls.slice(paused)))
    await click('prepareNative')
    await prepared()
    assert((await at('reviewLabel').innerText()).includes('原席'),'wrong second preload')
    await page.locator('#games button[data-id="full-native-16-bridge-right-2026135006"]').click()
    await page.waitForURL(url=>url.searchParams.get('id')?.includes('bridge-right'))
    await stopped()
    await page.waitForTimeout(200)
    assert(calls.at(-1)[0]==='park','new match did not park the earlier one')
    assert(!errors.length,JSON.stringify(errors))
    return {calls,errors}
  }finally{
    await page.goto(origin+'/duel-pulse')
    await page.unroute('**/player-data?matches=1',shortTimeout)
    await page.unroute('**/matches/client',mock)
    page.off('pageerror',bad)
  }
}
