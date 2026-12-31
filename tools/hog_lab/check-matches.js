// Run as a playwright-cli run-code --filename snippet in an existing tab.
async page => {
  const url='http://127.0.0.1:8773'
  const root=url+'/matches'
  const errors=[], checks=[]
  const assert=(ok,msg)=>{if(!ok)throw Error(msg)}
  const el=id=>page.locator('#'+id)
  const ready=async()=>page.waitForSelector('body[data-ready="true"]',{timeout:10000})
  const click=async id=>el(id).click({timeout:4500})
  const route=async name=>{
    await page.locator('[data-route="'+name+'"]').click({timeout:4500})
    await ready()
    assert(await page.locator('#routes .active').getAttribute('data-route')===name,'route '+name)
  }
  const tick=async t=>assert(await el('seek').inputValue()===String(t),'wrong tick '+t)
  const layout=async width=>{
    const result=await page.evaluate(()=>{
      const $=s=>document.querySelector(s)
      const clipped=[...document.querySelectorAll('.controls button,.file button,#jumps button,#plan button,#routes button')].filter(b=>b.clientWidth+2<b.scrollWidth)
      const h=s=>Math.round($(s).getBoundingClientRect().height)
      const rect=$('#field').getBoundingClientRect()
      return [document.documentElement.scrollWidth-innerWidth,clipped.length,h('#games'),h('#player'),Math.round(rect.width),h('#field')]
    })
    checks.push([width,result])
    assert(result[0]<=0&&!result[1]&&result[2]>25&&result[4]>200&&result[5]>200,'overflow or hidden content '+width+' '+result)
  }
  page.on('pageerror',e=>errors.push(e.message))
  page.on('response',r=>{if(r.status()>=400&&r.url()!==root+'/play')errors.push(r.status()+' '+r.url())})
  const size=page.viewportSize()
  const prior=page.url()
  try{
    await page.goto(root+'?id=bridge-left-2026134006&play=0')
    await ready()
    await tick(0)
    assert((await el('summary').innerText()).includes('塔损 0'),'left')
    await page.locator('#plan button').nth(1).click()
    await tick(21)
    await click('forward');await tick(22)
    await click('forward');await tick(23)
    assert(await page.locator('#hand .drawing').count()===1,'empty slot')
    await click('clear');await tick(167)
    await click('seat');await ready();await tick(167)
    assert((await el('seat').innerText())==='回原席','seat')
    await route('late');await click('firstHit');await tick(156)
    assert((await el('liveScore').innerText()).includes('507'),'hit amount')
    await click('back');await tick(155)
    assert((await el('liveScore').innerText()).includes('塔损 0'),'prior frame')
    await route('wait');await click('clear')
    assert((await el('summary').innerText()).includes('3549'),'no defense')
    await route('model');await click('clear')
    await el('rate').selectOption('4')
    await click('restart')
    await page.waitForFunction(()=>document.querySelector('#seek').value==='167'&&document.querySelector('#play').textContent==='继续',null,{timeout:6500})
    await click('play');await page.waitForTimeout(250)
    assert(Number(await el('seek').inputValue())>167,'continue')
    await click('clear')
    for(const [width,height] of [[1440,900],[1024,720],[820,960],[390,850],[360,740],[1280,800]]){
      await page.setViewportSize({width,height})
      await layout(width)
    }
    await click('nextPage')
    assert((await el('pageCount').innerText()).startsWith('2 /'),'pagination')
    await click('prevPage')
    await el('findMatch').fill('2026135006')
    await page.locator('[data-id="bridge-right-2026135006"]').click()
    await ready()
    await route('late');await click('firstHit');await tick(149)
    await route('model');await click('clear');await tick(153)
    await click('seat');await ready();await click('clear');await tick(154)
    await el('findMatch').fill('')
    await click('refresh')
    const file=await page.evaluate(async()=>{
      const id='bridge-left-2026134006'
      const reply=await fetch('/matches/play',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id})})
      return (await reply.json()).match
    })
    const upload=async match=>page.evaluate(match=>{
      const data=new DataTransfer()
      data.items.add(new File([JSON.stringify(match)],'test.json',{type:'application/json'}))
      const input=document.querySelector('#matchFile')
      input.files=data.files;input.dispatchEvent(new Event('change'))
    },match)
    await upload(file)
    await page.waitForFunction(()=>document.querySelector('#source').textContent.includes('本地导入'),null,{timeout:7000})
    await ready()
    await click('clear');await tick(167)
    await upload({...file,table:'invalid'})
    await page.waitForSelector('#libraryError:not([hidden])',{timeout:5500})
    await tick(167)
    assert(await page.locator('body[data-ready=true]').count()===1,'broken import replaced valid run')
    await page.goto(root+'?id=giant-1841006269&play=0')
    await ready();await click('clear')
    assert((await el('summary').innerText()).includes('用 5 费'),'giant')
    await page.goto(url+'/opening.html?seed=1844030008')
    await ready()
    assert((await el('source').innerText()).includes('1844030008'),'opening')
    assert(!errors.length,'browser errors '+errors.join(','))
    return {checks,errors}
  }finally{
    if(size)await page.setViewportSize(size)
    await page.goto(prior.startsWith(root)?prior:'about:blank')
  }
}
