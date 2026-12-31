// playwright-cli run-code --filename tools/hog_lab/check-duels.js
// Use a tab opened on the shared lab. Native tests require an explicitly enabled server.
async page=>{
  const base=new URL('/matches',page.url()).href
  const nativeId='full-native-royal-giant-20261229'
  const localId='full-royalesim-royal-giant-20261229'
  const errors=[],sizes=[],exports={}
  const assert=(ok,message)=>{if(!ok)throw new Error(message)}
  const at=id=>page.locator('#'+id)
  const click=async id=>at(id).click({timeout:5000})
  const ready=async()=>{
    await page.waitForSelector('body[data-ready="true"],#libraryError:not([hidden])',{timeout:240000})
    if(await at('libraryError').isVisible())throw Error(await at('libraryError').innerText())
  }
  const tick=async n=>assert(await at('seek').inputValue()===String(n),'wrong tick '+n)
  const onError=error=>errors.push(error.message)
  const onResponse=res=>{
    if(res.status()>=400&&!(res.status()===400&&res.url()===base+'/play'))
      errors.push(res.status()+' '+res.url())
  }
  page.on('pageerror',onError)
  page.on('response',onResponse)
  const original=page.viewportSize()||await page.evaluate(()=>({width:innerWidth,height:innerHeight}))
  const upload=async data=>page.evaluate(value=>{
    const transfer=new DataTransfer(), input=document.querySelector('#matchFile')
    transfer.items.add(new File([JSON.stringify(value)],'duel.json',{type:'application/json'}))
    input.files=transfer.files
    input.dispatchEvent(new Event('change'))
  },data)
  const roundTrip=async(id,bytes,end)=>{
    const [file]=await Promise.all([page.waitForEvent('download'),click('saveMatch')])
    assert(file.suggestedFilename()===id+'.json','download name')
    const stream=await file.createReadStream()
    let json=''
    for await(const part of stream)json+=part.toString()
    const record=JSON.parse(json)
    assert(record.format==='hog26.match/2'&&record.games.length===2&&
      json.length===bytes&&!json.includes('frames'),'invalid export '+json.length)
    exports[record.engine]=json.length
    await at('matchFile').setInputFiles(await file.path())
    await page.waitForFunction(()=>document.querySelector('#source').innerText.includes('本地导入'),null,{timeout:180000})
    await ready();await click('clear');await tick(end)
    assert(page.url()===base,'imported record leaked into link')
    const summary=await at('summary').innerText()
    for(const [change,reason] of [[{profile:'bad'},'版本'],[{checksum:'0'.repeat(64)},'对局内容']]){
      await upload({...record,...change})
      await page.waitForFunction(reason=>document.querySelector('#libraryError').textContent.includes(reason),
        reason,{timeout:5000})
      assert(await at('summary').innerText()===summary,'bad import replaced game')
      await tick(end)
    }
    return record
  }
  const layout=async(width,height)=>{
    await page.setViewportSize({width,height})
    const result=await page.evaluate(()=>{
      const bad=[...document.querySelectorAll('.controls button,.file button,#plan button,#routes button,#jumps button,#pick>.row button')]
        .filter(b=>b.clientWidth+2<b.scrollWidth).map(b=>b.innerText)
      const canvas=document.querySelector('#field')
      const pixels=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data
      const colors=new Set()
      for(let i=0;i<pixels.length;i+=4000)colors.add(pixels[i])
      return [document.documentElement.scrollWidth-innerWidth,bad,canvas.clientWidth,canvas.clientHeight,colors.size]
    })
    sizes.push([width,result])
    assert(result[0]<=0&&!result[1].length&&result[2]>200&&result[3]>200&&result[4]>20,
      'clipped controls or empty board '+width+' '+JSON.stringify(result))
  }
  try{
    const config=await page.evaluate(async()=>(await (await fetch('/player-data')).json()).duels)
    assert(!config.renderer,'网页示意检查不启动游戏窗口，请使用不带 --render-mumu 的服务')
    if(config.native){
      await page.goto(base+'?id='+nativeId+'&seat=1&play=0&tick=530')
      await ready();await tick(530)
      assert((await at('frequency').innerText()).includes('2816'),'native verification')
      assert((await page.locator('#plan .active').innerText()).includes('加农炮'),'native tap')
      assert(await at('elixir').innerText()==='5.04 费','native elixir')
      await click('back');await tick(529)
      await click('forward');await tick(530)
      assert(page.url().includes('tick=530')&&page.url().includes('play=0'),'lost tick in URL')
      await page.reload()
      await ready();await tick(530)
      await click('forward')
      assert(await at('elixir').innerText()==='2.05 费','native cost')
      await click('back')
      for(const [w,h] of [[1440,900],[1024,720],[820,960],[390,844],[360,740]])await layout(w,h)
      await page.setViewportSize(original)
      await click('clear');await tick(2815)
      await click('firstHit');assert(Number(await at('seek').inputValue())>0,'first hit')
      await click('restart');await page.waitForTimeout(450);await click('play')
      assert(+await at('seek').inputValue()>0,'playback')
      await roundTrip(nativeId,968,2778)
      await click('seat');await ready();await click('clear');await tick(2815)
    }else{
      await page.goto(base+'?id='+nativeId+'&play=0')
      await page.waitForSelector('#libraryError:not([hidden])',{timeout:10000})
      assert((await at('libraryError').innerText()).includes('速猪原生对战.cmd'),'missing native entry hint')
      assert(!await page.locator('body[data-ready="true"]').count(),'silent engine substitution')
    }
    await page.goto(base+'?id='+localId+'&play=0')
    await ready();await tick(0)
    const opening=()=>at('handbar').evaluate(b=>[b.innerText,...[...b.querySelectorAll('img')].map(i=>i.alt)].join(','))
    const before=await opening()
    await click('seat');await ready()
    assert(await opening()===before,'changed hand')
    await click('clear');await tick(1490)
    const record=await roundTrip(localId,728,1472)
    await click('newDuel')
    if(!config.native)assert(await page.locator('#duelEngine option[value=native]').isDisabled(),
      'native enabled on a local-only service')
    await at('duelEngine').selectOption('royalesim')
    await at('duelSeed').fill('20261229')
    await page.locator('#duelForm button[type=submit]').click()
    await ready()
    assert(page.url().includes(localId),'new match')
    await page.goto(new URL('/',base).href)
    await ready()
    await page.evaluate(value=>{
      const transfer=new DataTransfer(),input=document.querySelector('#openFile')
      transfer.items.add(new File([JSON.stringify(value)],'duel.json',{type:'application/json'}))
      input.files=transfer.files
      input.dispatchEvent(new Event('change'))
    },record)
    await page.waitForURL(base+'*')
    await ready();await click('clear');await tick(1472)
    assert((await at('source').innerText()).includes('本地导入'),'handoff from lab')
    // Two orders at 17.50 s. The selected player's tap must survive reload
    // and a seat change, even though both orders use exactly the same tick.
    await page.goto(base+'?id=full-royalesim-graveyard-20261229&play=0')
    await ready()
    const pair=page.locator('#plan button').filter({hasText:'17.50 秒'})
    assert(await pair.count()===2,'missing simultaneous orders')
    await pair.first().click()
    const checkFocus=async()=>{
      await tick(350)
      assert(new URL(page.url()).searchParams.get('focus')==='0','lost selected player')
      assert(await page.locator('#plan .active.own').count()===1,'wrong simultaneous order')
      assert((await at('liveScore').innerText()).includes('我方'),'wrong live cue')
    }
    await checkFocus()
    await page.reload();await ready();await checkFocus()
    await click('seat');await ready();await checkFocus()
    await pair.last().click();await tick(350)
    assert(await page.locator('#plan .active.enemy').count()===1,'cannot select opponent at same tick')
    await click('forward');await tick(351)
    assert(!new URL(page.url()).searchParams.has('focus'),'stale tap after stepping')
    await page.goto(base+'?id=bridge-left-2026134006&route=model&play=0')
    await ready();await click('clear');await tick(167)
    assert(!errors.length,errors.join(', '))
    return {sizes,exportBytes:exports,errors}
  }finally{
    page.off('pageerror',onError)
    page.off('response',onResponse)
    await page.setViewportSize(original)
  }
}
