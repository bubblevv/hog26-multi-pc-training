// playwright-cli run-code --filename tools/hog_lab/check-native-view.js
// Use the existing native lab tab. Inspect only the in-memory player.
async page=>{
  const base=new URL('/matches',page.url()).href
  const assert=(ok,msg)=>{if(!ok)throw Error(msg)}
  const config=await page.evaluate(async()=>(await (await fetch('/player-data')).json()).duels)
  assert(config.native&&!config.renderer,'网页示意检查只使用带 --native-mumu 且不带 --render-mumu 的服务')
  const errors=[]
  const onError=error=>errors.push(error.message)
  const ready=async()=>{
    await page.waitForSelector('body[data-ready="true"],#libraryError:not([hidden])',{timeout:240000})
    assert(await page.locator('#libraryError').isHidden(),await page.locator('#libraryError').textContent())
  }
  const open=async opponent=>{
    await page.goto(base+'?id=full-native-'+opponent+'-41&seat=1&play=0')
    await ready()
  }
  const finish=async(end,result)=>{
    await page.locator('#clear').click()
    assert(await page.locator('#seek').inputValue()===String(end),'wrong seat or end tick')
    assert((await page.locator('#liveScore').innerText()).includes('终局 · '+result),'wrong verdict')
  }
  const checkFocus=async(side,key)=>{
    assert(new URL(page.url()).searchParams.get('focus')===String(side),'ambiguous simultaneous taps')
    assert((await page.locator('#plan .active').innerText()).includes(key),'wrong highlighted tap')
    assert((await page.locator('#liveScore').innerText()).includes(key),'wrong live cue')
  }
  const probe=()=>page.evaluate(async()=>{
    const {Arena}=await import(location.origin+'/arena.js')
    const draw=Arena.prototype.draw,grid=document.querySelector('#grid')
    let arena
    // Capture the active instance without adding a debug API to the player.
    Arena.prototype.draw=function(...args){arena=this;return draw.apply(this,args)}
    try{grid.click();grid.click()}finally{Arena.prototype.draw=draw}
    const {frames,match}=arena.run
    const result={frames:frames.length,focus:arena.guide?.tap,arrows:0,arrowCards:0,
      skeletons:0,tombstones:0,wrong:0,poisonTick:-1,arrowTick:-1}
    const find=(list,key)=>list.filter(p=>arena.keys[p[1]]===key)
    for(const [t,f] of frames.entries()){
      const count=find(f.spells,'arrows').length
      if(count>result.arrows){result.arrows=count;result.arrowTick=t}
      if(result.poisonTick<0&&find(f.areas,'poison').length)result.poisonTick=t
      for(const u of f.units){
        if(arena.keys[u[3]]!=='tombstone')continue
        const type=arena.art.units.types[u[2]]
        if(u[7]===38&&type==='Skeleton')result.skeletons++
        else if(u[7]===250&&type==='Tombstone')result.tombstones++
        else result.wrong++
      }
    }
    const oval=arena.oval,image=arena.c.drawImage,marks=[]
    arena.oval=function(x,y,w,h,...rest){
      marks.push([x,y,w,h])
      return oval.call(this,x,y,w,h,...rest)
    }
    arena.c.drawImage=function(src,...args){
      if(src.src?.includes('/card/arrows'))result.arrowCards++
      return image.call(this,src,...args)
    }
    try{
      if(result.arrowTick>=0){
        arena.draw(result.arrowTick)
        const expected=find(frames[result.arrowTick].spells,'arrows').map(p=>[arena.x(p[3]),arena.y(p[4])])
        const dots=marks.filter(([, ,w,h])=>w===5&&h===9).map(([x,y])=>[x,y])
        result.positionsMatch=JSON.stringify(dots)===JSON.stringify(expected)
      }
      if(result.poisonTick>=0){
        marks.length=0
        arena.draw(result.poisonTick)
        const [zone]=find(frames[result.poisonTick].areas,'poison')
        result.poisonVisible=marks.some(([x,y,w,h])=>x===arena.x(zone[2])&&y===arena.y(zone[3])&&
          w===3.5*59&&h===3.5*48)
      }
    }finally{
      arena.oval=oval
      arena.c.drawImage=image
      arena.draw(Number(document.querySelector('#seek').value))
    }
    result.opponent=match.opponent
    return result
  })
  page.on('pageerror',onError)
  try{
    await open('giant')
    for(const [side,who,key] of [[1,'enemy','弓箭手'],[0,'own','野猪骑士']]){
      await page.locator('#plan .'+who).first().click()
      await checkFocus(side,key)
    }
    await page.reload()
    await ready()
    await checkFocus(0,'野猪骑士')
    const giant=await probe()
    assert(giant.frames===4317&&giant.arrows===30&&giant.positionsMatch&&!giant.arrowCards&&
      String(giant.focus)==='16,14',JSON.stringify(giant))
    await finish(4316,'胜')
    await open('graveyard')
    const graveyard=await probe()
    assert(graveyard.frames===3085&&graveyard.tombstones&&graveyard.skeletons&&
      !graveyard.wrong&&graveyard.poisonVisible,JSON.stringify(graveyard))
    await finish(3084,'负')
    assert(!errors.length,errors.join(', '))
    return {giant,graveyard,errors}
  }finally{page.off('pageerror',onError)}
}
