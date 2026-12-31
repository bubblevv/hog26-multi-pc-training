// Use the existing lab tab. No desktop recordings, frames, or requests for web battle assets.
async page=>{
  const entry=new URL('/matches',page.url()).href
  const at=id=>page.locator('#'+id)
  const assert=(ok,message)=>{if(!ok)throw Error(message)}
  const results=[],errors=[]
  const collect=error=>errors.push(String(error))
  const inspect=request=>{
    const path=new URL(request.url()).pathname
    if(/^\/(motion|unit|tower)\//.test(path)||['/arena.png','/matches/play'].includes(path))errors.push(path)
  }
  const bad=response=>{if(response.status()>=400)errors.push([response.status(),response.url()])}
  const wait=async(tick,seat,phase='paused')=>{
    await page.waitForFunction(([tick,seat,phase])=>{
      const el=id=>document.getElementById(id)
      return (el('libraryError')&&!el('libraryError').hidden)||document.body.dataset.client==='closed'||
        (document.body.dataset.client===phase&&Number(el('seek').value)===tick&&
         el('clientTowers').dataset.tick===String(tick)&&
         el('seat').textContent===(seat?'回原席':'换边'))
    },[tick,seat,phase],{timeout:240000})
    const status=await page.evaluate(()=>document.body.dataset.client)
    assert(status===phase&&await at('libraryError').isHidden(),
           await at('libraryError').textContent()+' '+await at('clientHint').textContent())
  }
  const towers=()=>page.locator('#clientTowers b').allTextContents()
  const download=async(id,bytes)=>{
    const [file]=await Promise.all([page.waitForEvent('download'),at('saveMatch').click()])
    const stream=await file.createReadStream()
    let raw=''
    for await(const piece of stream)raw+=piece.toString()
    const record=JSON.parse(raw)
    assert(file.suggestedFilename()===id+'.json'&&raw.length===bytes&&record.level===16&&
      record.bridge.moves.length===3&&record.games.length===2&&!raw.includes('frames'),'saved pair '+id)
    return {file,raw}
  }
  const view=page.viewportSize()
  page.on('request',inspect)
  page.on('response',bad)
  page.on('pageerror',collect)
  try{
    const right='full-native-16-bridge-right-2026135006'
    const left='full-native-16-bridge-left-2026134006'
    await page.goto(entry+'?id='+right+'&seat=1&tick=40&play=0&background=1')
    await wait(40,1)
    const base=new URL('/matches',page.url()).href
    const query=new URL(page.url()).searchParams
    assert(query.get('id')===right&&query.get('seat')==='1'&&query.get('tick')==='40'&&query.get('play')==='0',
           'direct link '+page.url())
    await at('newDuel').click()
    assert((await at('duelNote').textContent()).includes('16 级'),'new match level')
    assert(await at('duelEngine').inputValue()==='native','default engine')
    await at('duelEnemy').selectOption('bridge-left')
    await at('duelEngine').selectOption('royalesim')
    assert(await at('duelEnemy').inputValue()==='mirror','computer accepted native opening')
    await at('cancelDuel').click()
    for(const [id,first,balances,side] of [[right,40,['8.3140','6.3318','5.3496'],2],
                                           [left,21,['7.9758','6.9936','5.0114'],0]]){
      if(id===left){
        await at('findMatch').fill(left)
        await page.locator('[data-id="'+left+'"]').click()
        await page.waitForFunction(()=>document.querySelector('#title').innerText.includes('左桥'))
        await page.locator('#clientJumps button').first().click()
      }
      for(const seat of [1,0]){
        if(!seat){
          await at('seat').click()
          await wait(600,0)
          await page.locator('#clientJumps button').first().click()
        }
        await wait(first,seat)
        const labels=await page.locator('#clientJumps button').allTextContents()
        const names=id===right?['冰人','小骷髅']:['小骷髅','冰人']
        assert(labels.length===3&&labels[0].startsWith(names[0])&&labels[1].startsWith(names[1])&&
          labels[2].includes('30.00'),'jump order '+labels)
        assert((await at('title').textContent()).includes('16 级'),'level')
        assert((await at('liveScore').textContent()).includes('塔损 0'),'initial tower loss')
        const start=await towers()
        assert(start.slice(0,4).join()==='4858,7728,4858,'+balances[0],'starting HP or elixir '+start)
        await page.locator('#clientJumps button').nth(1).click()
        await wait(first+1,seat)
        const firstBalance=(await towers())[3]
        assert(firstBalance===balances[1],'first cost '+id+' seat '+seat+' got '+firstBalance)
        await at('forward').click()
        await wait(first+2,seat)
        const secondBalance=(await towers())[3]
        assert(secondBalance===balances[2],'second cost '+id+' seat '+seat+' got '+secondBalance)
        if(seat&&id===right){
          for(const width of [360,820,1440]){
            await page.setViewportSize({width,height:850})
            assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth&&
              document.querySelector('#field').getBoundingClientRect().width===0&&
              [...document.querySelectorAll('#clientPanel button,#clientTowers b')].every(b=>b.scrollWidth<=b.clientWidth+2)),
              'overflow or duplicate web battle at '+width)
          }
          await page.setViewportSize(view)
          await at('play').click()
          await page.waitForFunction(()=>Number(document.querySelector('#seek').value)>190,null,{timeout:30000})
          await at('play').click()
        }
        await page.locator('#clientJumps button').last().click()
        await wait(600,seat)
        const hp=await towers()
        assert(hp[side]==='4351'&&(await at('liveScore').innerText()).includes('塔损 507'),'wrong wave '+hp)
        const dealt=(id===right?[2092,1702]:[1962,1832])[seat]
        assert(4858-Number(hp[side+4])===dealt&&(await at('explain').textContent()).includes(String(dealt)),
               'counterattack '+hp)
        assert((await at('liveScore').innerText()).includes('首波结束 · 反打 '+dealt),'first wave label')
        results.push({id,seat,balances:[start[3],firstBalance,secondBalance],hp})
      }
      // Keep the same player alive for the second entry.
      if(id===right){
        await download(id,2010)
        await at('seat').click()
        await wait(600,1)
      }else{
        const {file,raw}=await download(id,2029)
        await at('matchFile').setInputFiles(await file.path())
        await page.waitForFunction(()=>document.querySelector('#source').innerText.includes('本地导入'))
        await page.waitForFunction(()=>document.body.dataset.client==='playing'&&Number(document.querySelector('#seek').value)>=23,
                                   null,{timeout:60000})
        assert(page.url()===base+'?background=1','import changed background mode or exposed private data')
        assert((await download(id,2029)).raw===raw,'re-export changed the pair')
      }
    }
    assert(!errors.length,JSON.stringify(errors))
    return {entry,base,results}
  }finally{
    page.off('request',inspect)
    page.off('response',bad)
    page.off('pageerror',collect)
    await page.setViewportSize(view)
    if(await at('clientClose').isVisible()&&await at('clientClose').isEnabled())await at('clientClose').click()
  }
}
