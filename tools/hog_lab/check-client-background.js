// Run from /duel-pulse. Exercise navigation without opening either MuMu instance.
async page=>{
  const origin=new URL(page.url()).origin
  const id='full-native-16-bridge-right-2026135006'
  const assert=(ok,message)=>{if(!ok)throw Error(message)}
  const calls=[],errors=[]
  const intercept=async route=>{
    const request=route.request(),path=new URL(request.url()).pathname
    if(path==='/matches/list')return route.continue()
    const data=request.postDataJSON()
    if(path!=='/matches/client'||data?.op==='show'){
      errors.push([path,data?.op])
      return route.abort()
    }
    if(data?.op!=='open')return route.fulfill({json:{phase:'starting',target:0,playing:false}})
    calls.push([data.id||'import',data.seat,data.background===true])
    // Only the session and navigation are under test. No battle observations.
    const game={end:100,actions:'',winner:0}
    const match={engine:'native',level:16,opponent:'mirror',seed:1,games:[game,game]}
    const full={engine:'native',title:'Test',enemy:'hog-rider',size:0,winners:[0,0]}
    const run={match,full,clear:100,route:'full',client:true,record:{seat:data.seat,form:'base'},events:[]}
    return route.fulfill({json:{session:'test',phase:'starting',target:data.tick,playing:data.playing,run}})
  }
  const ready=()=>page.locator('body.game-client[data-ready="true"]').waitFor({timeout:10000})
  const pattern='**/matches/*'
  await page.route(pattern,intercept)
  try{
    await page.goto(origin+'/matches?id='+id+'&seat=1&tick=40&play=0&background=1')
    await ready()
    const base=new URL('/matches',page.url()).href
    await page.locator('#seat').click()
    await page.waitForURL(url=>url.searchParams.get('seat')==='0')
    await page.reload()
    await ready()
    await page.evaluate(()=>{
      const input=document.querySelector('#matchFile'),data=new DataTransfer()
      data.items.add(new File(['{"engine":"native"}'],'local.json',{type:'application/json'}))
      input.files=data.files
      input.dispatchEvent(new Event('change'))
    })
    await page.locator('#source').filter({hasText:'本地导入'}).waitFor()
    const imported=page.url()
    await page.reload()
    await ready()
    assert(calls.length===5&&calls[3][0]==='import'&&calls.every(c=>c[2]),'background lost '+JSON.stringify(calls))
    assert(imported===base+'?background=1','unexpected import URL '+imported)
    await page.goto(base+'?id='+id+'&seat=1&play=0')
    await ready()
    assert(calls.length===6&&!calls[5][2],'normal viewing changed')
    assert(!errors.length,JSON.stringify(errors))
    return {backgroundOpens:5,normalOpens:1,imported}
  }finally{
    await page.goto(origin+'/duel-pulse')
    await page.unroute(pattern,intercept)
  }
}
