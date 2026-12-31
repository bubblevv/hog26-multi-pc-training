// playwright-cli run-code --filename tools/hog_lab/check-client.js
// Run only on a lab started with --render-mumu. Reuses one tab and MuMu scene.
async page=>{
  const base=new URL('/matches',page.url()).href
  // Opening the old pair explicitly keeps the legacy acceptance test available.
  const legacy='full-native-royal-giant-20261229'
  const config=await page.evaluate(async()=>(await (await fetch('/player-data?matches=1')).json()).duels)
  const upgraded=config.nativeLevel===16&&new URL(page.url()).searchParams.get('id')!==legacy
  const id=upgraded?'full-native-16-royal-giant-20261229':legacy
  const [early,late]=upgraded?[
    [210,'加农炮','3.3400','0.3578','4368,7728,4858,3.3400,4802,7728,4858,2.3400'],
    [760,'野猪骑士','4.1300','0.1478','4368,7728,4858,4.1300,4455,7728,4858,4.1300']
  ]:[
    [250,'野猪骑士','4.0520','0.0698'],
    [530,'加农炮','5.0360','2.0538','1080,2400,1512,5.0360,1279,2400,612,1.0360']
  ]
  const endings=upgraded?[
    [0,3511,'2233,7728,4858,0.5957,3078,5193,0,3.5957'],
    [1,3511,'2551,7728,4858,3.5957,3078,4179,0,3.5957']
  ]:[
    [0,2778,'0,0,0,0.4276,1221,2400,525,1.4276'],
    [1,2815,'0,0,0,1.7485,1221,2400,525,2.7485']
  ]
  const sizes=[],errors=[],terminals=[],timings={}
  let saved,review=false
  const assert=(ok,m)=>{if(!ok)throw Error(m)}
  const at=id=>page.locator('#'+id)
  const click=id=>at(id).click({timeout:5000})
  const original=page.viewportSize()||await page.evaluate(()=>({width:innerWidth,height:innerHeight}))
  const bad=e=>errors.push(String(e))
  const response=r=>{
    if(r.status()>=400)bad([r.status(),r.url(),r.request().postDataJSON()?.op])
    if(!saved&&r.url().endsWith('/matches/client')&&r.request().postDataJSON()?.id===id)
      saved=r.json().then(data=>data.run.match)
  }
  const request=r=>{
    const route=new URL(r.url()).pathname
    if(/^\/(motion|unit|tower)\//.test(route)||route==='/arena.png'||route==='/matches/play'&&!review)bad(route)
    if(route==='/matches/client'){
      const data=r.postDataJSON()
      if(data?.op==='show'||(data?.op==='open'&&!data.background))bad('foreground request')
    }
  }
  const backgroundOnly=route=>{
    const data=route.request().postDataJSON()
    if(data?.op==='show'||(data?.op==='open'&&!data.background))return route.abort()
    return route.continue()
  }
  const wait=async(phase,raw=null)=>{
    await page.waitForFunction(([phase,raw])=>{
      const p=document.body.dataset.client
      return p==='closed'||(p===phase&&(!raw||document.querySelectorAll('#clientTowers b')[3].innerText===raw))
    },[phase,raw],{timeout:210000})
    const actual=await page.evaluate(()=>[document.body.dataset.client,document.querySelector('#clientHint').innerText])
    assert(actual[0]===phase,JSON.stringify(actual))
  }
  const tick=async n=>assert(await at('seek').inputValue()===String(n),'expected tick '+n)
  const towers=()=>page.locator('#clientTowers b').allTextContents()
  const layout=async(width,height)=>{
    await page.setViewportSize({width,height})
    const info=await page.evaluate(()=>{
      const rect=id=>document.querySelector(id).getBoundingClientRect()
      const bad=[...document.querySelectorAll('.controls button,.file button,#plan button,#routes button,#clientPanel button,#clientTowers b')]
        .filter(b=>b.clientWidth+2<b.scrollWidth).map(b=>b.innerText)
      return [document.documentElement.scrollWidth-innerWidth,bad,rect('#field').width,
        rect('#clientPanel').top-rect('#clock').bottom,rect('#liveScore').top-rect('#clientPanel').bottom]
    })
    sizes.push([width,...info])
    assert(info[0]<=0&&!info[1].length&&info[2]===0&&info[3]>=0&&info[4]>=0,'layout '+JSON.stringify(sizes))
  }
  try{
    assert(config.renderer,'need --render-mumu')
    await page.route('**/matches/client',backgroundOnly)
    page.on('pageerror',bad)
    page.on('request',request)
    page.on('response',response)
    if(config.resumePlayback&&upgraded){
      review=true
      await page.goto(base+'?id='+id+'&seat=1&quick=1&play=0&background=1')
      await at('startNative').waitFor()
      timings.quickMs=Math.round(await page.evaluate(()=>performance.now()))
      review=false
      const start=Date.now()
      await click('startNative')
      await at('play').filter({hasText:'暂停'}).waitFor()
      await click('play')
      await wait('paused','7.6020')
      await tick(0)
      timings.nativeMs=Date.now()-start
      const opening=await towers()
      assert(opening.join(',')==='4858,7728,4858,7.6020,4858,7728,4858,7.6020','start HP and mana '+opening)
      await page.locator('#clientJumps button').filter({hasText:'下猪'}).click()
    }else await page.goto(base+'?id='+id+'&seat=1&tick='+late[0]+'&play=0&background=1')
    await wait('paused',late[2])
    await tick(late[0])
    assert((await towers()).join(',')===late[4],'tower HP or mana')
    assert((await at('liveScore').innerText()).includes(late[1]),late[1])
    if(config.resumePlayback){
      const start=Date.now()
      const response=page.waitForResponse(r=>r.url().endsWith('/matches/client')&&r.request().postDataJSON()?.op==='open')
      await page.reload()
      const data=await (await response).json()
      assert(data.frame?.tick===late[0],'lost loaded client on reload')
      await wait('paused',late[2])
      timings.reloadMs=Date.now()-start
      await tick(late[0])
      assert((await towers()).join(',')===late[4],'reloaded resources')
    }
    if(['8775','8776','8777'].includes(new URL(base).port)){
      // Simulate a refused loopback request without stopping the user's lab.
      await page.route('**/matches/list',route=>route.abort('connectionrefused'),{times:1})
      await click('refresh')
      await at('libraryError').filter({hasText:'速猪原生对战.cmd'}).waitFor({timeout:5000})
      await click('refresh')
      await at('libraryError').waitFor({state:'hidden',timeout:5000})
      await tick(late[0])
    }
    for(const [w,h] of [[1440,900],[1024,720],[820,960],[390,844],[360,740]])await layout(w,h)
    await page.setViewportSize(original)
    await click('forward')
    await wait('paused',late[3])
    await tick(late[0]+1)
    await page.locator('#clientJumps button').filter({hasText:upgraded?'架炮':'下猪'}).click()
    await wait('paused',early[2])
    await tick(early[0])
    assert(!early[4]||(await towers()).join(',')===early[4],'early tower HP or mana')
    assert((await at('liveScore').innerText()).includes(early[1]),early[1])
    await click('forward')
    await wait('paused',early[3])
    await tick(early[0]+1)
    const [file]=await Promise.all([page.waitForEvent('download'),click('saveMatch')])
    const stream=await file.createReadStream()
    let raw=''
    for await(const part of stream)raw+=part.toString()
    assert(file.suggestedFilename()===id+'.json'&&raw.length===(upgraded?1149:968)&&!raw.includes('frames')&&
      raw===JSON.stringify(await saved),'download')
    // Watch the interval between the hog and the cannon at the default game
    // speed. Check the live HP updates as well as the exact, paused seeks.
    assert(await at('rate').inputValue()==='1','default playback rate')
    const start=Date.now()
    await click('play')
    await wait('playing')
    await page.waitForFunction(t=>Number(document.querySelector('#seek').value)>t||
      document.body.dataset.client==='closed',late[0],{timeout:90000})
    const normalMs=Date.now()-start
    const after=await towers()
    assert(after.slice(0,3).join(',')===late[4].split(',').slice(0,3).join(','),'normal playback tower HP '+after)
    await click('play')
    await wait('paused')
    const paused=Number(await at('seek').inputValue())
    assert(paused>late[0]&&page.url().includes('tick='+paused),'pause')
    const frozen=await towers()
    await page.waitForTimeout(1500)
    await tick(paused)
    assert((await towers()).join(',')===frozen.join(','),'paused client state changed')
    await click('seat')
    await page.waitForFunction(()=>document.querySelector('#seat').textContent==='换边')
    await wait('paused')
    await tick(paused)
    assert((await towers()).join(',')===frozen.join(','),'different early tower HP or elixir after seat switch')
    if(config.resumePlayback&&upgraded){
      await click('play')
      await wait('playing')
      await page.waitForFunction(t=>Number(document.querySelector('#clientTowers').dataset.tick)>t,paused,{timeout:10000})
      const last=Number(await at('seek').inputValue())
      const startReview=Date.now()
      await click('quickMode')
      await page.locator('body.quick-review[data-ready="true"]').waitFor({timeout:5000})
      const stop=Number(await at('seek').inputValue())
      assert(stop>=last,'review jumped backwards')
      timings.toReviewMs=Date.now()-startReview
      const opened=page.waitForResponse(r=>r.url().endsWith('/matches/client')&&r.request().postDataJSON()?.op==='open')
      const startReplay=Date.now()
      await click('startNative')
      const reply=await (await opened).json()
      assert(reply.frame?.tick===stop,'review lost paused frame '+JSON.stringify([last,stop,reply.frame?.tick]))
      await page.waitForFunction(t=>Number(document.querySelector('#clientTowers').dataset.tick)>t,stop,{timeout:8000})
      timings.fromReviewMs=Date.now()-startReplay
      timings.reviewTicks=[last,stop,reply.frame.tick]
    }
    await at('rate').selectOption('4')
    await click('restart')
    await wait('playing')
    for(const [seat,end,values] of endings){
      if(seat){
        await click('seat')
        await page.waitForFunction(()=>document.querySelector('#seat').textContent==='回原席')
        await click('restart')
        await wait('playing')
      }
      await wait('ended',values.split(',')[3])
      await tick(end)
      const hp=await towers()
      assert(hp.join(',')===values,'end '+seat+' '+hp)
      const result=await at('clientHint').innerText()
      assert(result.includes(upgraded?'1 ∶ 0':'0 ∶ 3')&&result.includes(upgraded?'速猪胜':'速猪负'),'crowns '+result)
      terminals.push({seat,end,hp,result})
      await page.waitForTimeout(4500)
    }
    await at('matchFile').setInputFiles(await file.path())
    await page.waitForFunction(()=>document.querySelector('#source').innerText.includes('本地导入'))
    await wait('playing')
    assert(page.url()===base+'?background=1','import changed background mode or exposed private data')
    await click('clientClose')
    await wait('closed')
    assert(!errors.length,errors.join(','))
    return {id,sizes,paused,normalMs,bytes:raw.length,terminals,timings}
  }finally{
    page.off('pageerror',bad)
    page.off('request',request)
    page.off('response',response)
    await page.setViewportSize(original)
    if(await at('clientClose').isVisible()&&await at('clientClose').isEnabled())await click('clientClose')
    await page.unroute('**/matches/client',backgroundOnly)
  }
}
