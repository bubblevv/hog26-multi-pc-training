// Run from /duel-pulse on the current native lab. Never start a game in this test.
async page=>{
  const base=new URL('/matches',page.url()).href
  const rg='full-native-16-royal-giant-20261229'
  const at=id=>page.locator('#'+id)
  const click=id=>at(id).click({timeout:6000})
  const errors=[],layouts=[],sizes={}
  const assert=(ok,message)=>{if(!ok)throw Error(message)}
  const bad=e=>errors.push(String(e))
  const original=page.viewportSize()||await page.evaluate(()=>({width:innerWidth,height:innerHeight}))
  let releaseList,firstList=false
  const pending=new Promise(resolve=>{releaseList=resolve})
  const inspect=async route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname
    if(path==='/matches/list'){
      if(request.postDataJSON().scope==='full')firstList=true
      else if(firstList)await pending
    }
    if(path==='/matches/client'||path==='/matches/new'||path==='/arena.png'||
       /^\/(motion|unit|tower)\//.test(path)||(path==='/player-data'&&!url.search)){
      errors.push(path)
      return route.abort()
    }
    return route.continue()
  }
  const ready=()=>page.waitForSelector('body.quick-review[data-ready="true"]',{timeout:15000})
  const tick=async n=>assert(await at('seek').inputValue()===String(n),'expected tick '+n+' at '+page.url())
  const layout=async(width,height)=>{
    await page.setViewportSize({width,height})
    const issues=await page.evaluate(()=>{
      const rect=id=>document.getElementById(id).getBoundingClientRect()
      const issues=[...document.querySelectorAll('#reviewPanel button,#tapInfo>*,#plan button,#routes button,.controls button')]
        .filter(e=>e.scrollWidth>e.clientWidth+2).map(e=>e.textContent)
      if(document.documentElement.scrollWidth>innerWidth)issues.push('page')
      if(rect('field').width||rect('clientPanel').width||rect('tapGrid').width<72)issues.push('field')
      if(rect('reviewHead').top<rect('clock').bottom-1)issues.push('clock')
      for(const id of ['tapGrid','tapInfo']){
        if(rect(id).top<rect('reviewHead').bottom-1||rect(id).bottom>rect('reviewJumps').top+1)issues.push(id)
      }
      if(rect('reviewPanel').scrollHeight>rect('reviewPanel').height+2)issues.push('panel')
      return issues
    })
    layouts.push([width,height,issues])
  }
  page.on('pageerror',bad)
  await page.route('**/*',inspect)
  try{
    await page.goto(base)
    await ready()
    assert(page.url().includes(rg)&&await at('play').innerText()==='播放','default quick selection')
    const open=await page.evaluate(()=>performance.now())
    const initialCount=await at('total').innerText()
    if(firstList){
      const full=page.waitForResponse(response=>response.url().endsWith('/matches/list')&&
        !response.request().postDataJSON().scope,{timeout:12000})
      await page.locator('#reviewJumps button').filter({hasText:'架炮'}).click()
      await tick(210)
      releaseList()
      const all=await (await full).json()
      await page.waitForFunction(n=>parseInt(document.querySelector('#total').innerText)===n,
        all.items.length,{timeout:10000})
      await tick(210)
      assert(page.url().includes(rg),'full list changed first match')
    }else releaseList()
    await click('restart')
    await page.waitForFunction(()=>Number(document.querySelector('#seek').value)>0,null,{timeout:4000})
    await click('play')
    for(const [label,t] of [['架炮',210],['下猪',760]]){
      await page.locator('#reviewJumps button').filter({hasText:label}).click()
      await tick(t)
      assert(await page.locator('#plan button.active').count()===1,'active action')
    }
    await click('seat')
    await page.waitForURL(url=>url.searchParams.get('seat')==='1')
    await tick(760)
    await click('clear')
    await tick(3511)
    assert((await at('tapResult').innerText()).includes('2551 / 7728 / 4858'),'end HP')
    await page.reload()
    await ready()
    await tick(3511)
    for(const [lane,seed,t,first,second,hits] of [
      ['right',2026135006,40,'戈仑冰人','骷髅兵',[2092,1702]],['left',2026134006,21,'骷髅兵','戈仑冰人',[1962,1832]]]){
      const id='full-native-16-bridge-'+lane+'-'+seed
      await page.goto(base+'?id='+id+'&quick=1&seat=1&tick='+t+'&play=0&background=1')
      await ready()
      sizes[lane]=await page.evaluate(()=>Object.fromEntries(performance.getEntriesByType('resource')
        .filter(r=>/\/(player-data|matches\/play)/.test(r.name)).map(r=>[new URL(r.name).pathname,r.encodedBodySize])))
      assert(sizes[lane]['/player-data']>0&&sizes[lane]['/player-data']<15000,'large player data')
      for(const seat of [1,0]){
        if(!seat){
          await click('seat')
          await page.waitForURL(url=>url.searchParams.get('seat')==='0')
        }
        await tick(t)
        assert((await at('tapName').textContent()).includes(first),'first tap '+lane)
        await click('nextTap')
        await tick(t+1)
        assert((await at('tapName').textContent()).includes(second),'second tap '+lane)
        await click('prevTap')
        await tick(t)
        assert((await at('tapResult').innerText()).includes('塔损 507 · 反打 '+hits[seat]),'counterpush '+lane)
        assert(await page.locator('#tapMarks .current').count()===1,'tap marker')
      }
      if(lane==='right'){
        for(const [w,h] of [[1440,900],[1280,720],[1024,768],[820,960],[390,844],[360,740],[320,640]])await layout(w,h)
        await page.setViewportSize(original)
      }
    }
    const input=await page.evaluate(async id=>(await (await fetch('/matches/play',{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id})})).json()).match,rg)
    await page.evaluate(match=>{
      const file=document.querySelector('#matchFile'),data=new DataTransfer()
      data.items.add(new File([JSON.stringify(match)],'local.json',{type:'application/json'}))
      file.files=data.files
      file.dispatchEvent(new Event('change'))
    },input)
    await at('source').filter({hasText:'本地导入'}).waitFor()
    const query=new URL(page.url()).searchParams
    assert(query.get('background')==='1'&&query.get('quick')==='1'&&!query.get('id'),'private import '+page.url())
    await page.reload()
    await ready()
    assert(!errors.length,JSON.stringify(errors))
    assert(layouts.every(x=>x[2].length===0),JSON.stringify(layouts))
    return {quickReadyMs:Math.round(open),initialCount,fullCount:await at('total').innerText(),sizes,layouts,errors}
  }finally{
    releaseList()
    await page.goto(new URL('/duel-pulse',base).href)
    await page.unroute('**/*',inspect)
    page.off('pageerror',bad)
    await page.setViewportSize(original)
  }
}
