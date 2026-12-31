// Real, background playback. Run from /duel-pulse with the render VM free.
async page=>{
  const base=new URL('/matches',page.url()).href
  const id='full-native-16-royal-giant-20261229'
  const at=id=>page.locator('#'+id)
  const click=id=>at(id).click({timeout:5000})
  const assert=(ok,m)=>{if(!ok)throw Error(m)}
  const errors=[],opens=[],times={}
  const check=async route=>{
    const req=route.request().postDataJSON()
    if(req.op==='show'||req.op==='open'&&!req.background){
      errors.push('unexpected foreground request')
      return route.abort()
    }
    if(req.op==='open')opens.push([req.tick,req.playing,req.seat])
    await route.continue()
  }
  const pattern='**/matches/client'
  const bad=e=>errors.push(String(e))
  const response=()=>page.waitForResponse(r=>r.url().endsWith('/matches/client')&&
    r.request().postDataJSON()?.op==='open').then(r=>r.json())
  await page.route(pattern,check)
  page.on('pageerror',bad)
  try{
    await page.goto(base+'?id='+id+'&seat=1&quick=1&tick=760&play=0&background=1')
    await at('prepareNative').waitFor({timeout:6000})
    assert(opens.length===0,'automatic launch')
    const start=Date.now()
    const [first]=await Promise.all([response(),click('prepareNative')])
    assert(first.session&&first.run.events.some(e=>e.t===760&&e.key==='hog-rider'),'missing command')
    // The instruction viewer must remain usable without retargeting the game.
    await click('prevTap')
    assert(await at('seek').inputValue()!=='760','blocked review')
    await page.locator('#reviewJumps button').filter({hasText:'下猪'}).click()
    await page.waitForFunction(()=>document.querySelector('#prepareNative').innerText.includes('释放')||
      !document.querySelector('#libraryError').hidden,null,{timeout:210000})
    assert(await at('libraryError').isHidden(),await at('libraryError').innerText())
    times.preloadMs=Date.now()-start
    const clickTime=Date.now()
    const [opened]=await Promise.all([response(),click('startNative')])
    const f=opened.frame
    assert(f?.tick===760&&f.raw[0]===41300&&f.hp.join(',')==='7728,4368,4858,7728,4455,4858',
      'expected preloaded frame '+JSON.stringify(f))
    assert(opened.session!==first.session&&opened.playing,'session not transferred')
    await page.waitForFunction(()=>document.body.dataset.client==='playing'&&
      Number(document.querySelector('#clientTowers').dataset.tick)>760,null,{timeout:8000})
    times.playingMs=Date.now()-clickTime
    await click('play')
    await page.waitForFunction(()=>document.body.dataset.client==='paused')
    const tick=Number(await at('seek').inputValue())
    const mana=await page.locator('#clientTowers b').nth(3).innerText()
    assert(Number(mana)<1,'hog cost '+mana)
    await click('quickMode')
    await page.locator('body.quick-review[data-ready="true"]').waitFor()
    assert(await at('seek').inputValue()===String(tick),'review lost tick')
    const again=Date.now()
    const [resumed]=await Promise.all([response(),click('startNative')])
    assert(resumed.frame?.tick===tick,'resumption restarted battle')
    await page.waitForFunction(t=>Number(document.querySelector('#clientTowers').dataset.tick)>t,tick,{timeout:8000})
    times.resumedMs=Date.now()-again
    await click('clientClose')
    await page.locator('body[data-client="closed"]').waitFor()
    assert(!errors.length&&opens.length===3,JSON.stringify({errors,opens}))
    return {id,tick,mana,opens,times,errors}
  }finally{
    if(await at('clientClose').isVisible()&&await at('clientClose').isEnabled())await click('clientClose')
    if(await at('prepareNative').isVisible()&&await at('prepareNative').innerText()!=='提前载入')await click('prepareNative')
    await page.goto(new URL('/duel-pulse',base).href)
    await page.unroute(pattern,check)
    page.off('pageerror',bad)
  }
}
