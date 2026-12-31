// Run on the client-enabled lab with both dedicated MuMu instances available.
// Keep the legacy recording, then generate or recheck its level-16 counterpart.
async page=>{
  const original='full-native-royal-giant-20261229'
  const id='full-native-16-royal-giant-20261229'
  const base=new URL('/matches',page.url()).href
  const assert=(ok,message)=>{if(!ok)throw Error(message)}
  const at=id=>page.locator('#'+id)
  const events=[]
  const log=response=>{
    const path=new URL(response.url()).pathname
    if(response.status()>=400||path==='/matches/play')events.push([path,response.status()])
    if(path==='/matches/client'){
      const data=response.request().postDataJSON()
      // Chromium can omit the body of the pagehide/close beacon.
      if(data?.op==='open'||data?.wait)events.push([data.op,response.status()])
    }
    if(path==='/matches/new')events.push(['new',response.status()])
  }
  const wait=async phase=>{
    await page.waitForFunction(phase=>{
      const body=document.body.dataset
      return body.client===phase||!document.getElementById('libraryError').hidden
    },phase,{timeout:210000})
    assert(await at('libraryError').isHidden(),await at('libraryError').innerText())
  }
  const config=await page.evaluate(async()=>(await (await fetch('/player-data?matches=1')).json()).duels)
  assert(config.renderer&&config.native,'need --native-mumu and --render-mumu')
  page.on('response',log)
  try{
    await page.goto(base+'?id='+original+'&seat=1&tick=530&play=0&background=1')
    await wait('paused')
    assert(await at('seek').inputValue()==='530','cannon')
    await at('newDuel').click()
    await at('duelEngine').selectOption('native')
    await at('duelEnemy').selectOption('royal-giant')
    await at('duelSeed').fill('20261229')
    const progress=await page.evaluateHandle(()=>{
      const box=document.querySelector('#notice'),labels=new Set()
      const observer=new MutationObserver(()=>labels.add(box.textContent))
      observer.observe(box,{childList:true})
      return ()=>{observer.disconnect();return [...labels]}
    })
    const request=page.waitForResponse(r=>r.url().endsWith('/matches/new'),{timeout:600000})
    await page.locator('#duelForm button[type=submit]').click()
    const response=await request
    const data=await response.json()
    const labels=await progress.evaluate(read=>read())
    await progress.dispose()
    assert(!labels.some(s=>s.includes('复核复核')),'duplicated verification progress')
    const phases=[...new Set(labels.map(s=>s.match(/(?:复核)?(?:原席|换边) · 已推演/)?.[0]).filter(Boolean))]
    assert(response.ok()&&data.id===id&&data.size>0&&data.size<4096,JSON.stringify(data))
    await wait('playing')
    assert(page.url().includes('id='+id)&&page.url().includes('seat=0'),'new library item')
    // The first 'playing' response can still be tick zero. Require a real
    // advance in the replacement battle, with no manual play or seek request.
    await page.waitForFunction(()=>Number(document.querySelector('#seek').value)>=20||
      document.body.dataset.client==='closed',null,{timeout:30000})
    const tick=Number(await at('seek').inputValue())
    assert(await page.evaluate(()=>document.body.dataset.client==='playing')&&
      tick>=20&&Number(await at('seek').getAttribute('max'))>tick,'client did not advance in seat 0')
    assert((await at('title').innerText()).includes('16 级'),'new pair is missing its level')
    assert((await page.locator('#clientTowers b').allTextContents())[1]==='7728','king level mismatch')
    assert(JSON.stringify(events)===JSON.stringify([['open',200],['close',200],['new',200],['open',200]]),
      JSON.stringify(events))
    await at('clientClose').click()
    await wait('closed')
    return {events,...data,tick,phases}
  }finally{
    page.off('response',log)
  }
}
