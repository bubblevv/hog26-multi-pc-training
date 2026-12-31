// playwright-cli run-code --filename tools/hog_lab/check-distill.js
// Requires at least one recorded candidate with its original comparison.
async page=>{
  const base=new URL('/matches',page.url()).href
  const entries=await page.evaluate(async()=>(
    await fetch('/matches/list',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({scope:'full'})})).json())
  const candidate=entries.items.find(r=>r.id.includes('-distill-'))
  if(!candidate)throw Error('No paired distillation recording')
  const [original,hash]=candidate.id.split('-distill-')
  const short=hash.slice(0,6)
  const attempts=[]
  const block=route=>{attempts.push(route.request().url());return route.abort()}
  const pattern='**/matches/client'
  const check=(ok,msg)=>{if(!ok)throw Error(msg)}
  const search=page.locator('#findMatch')
  const active=page.locator('#games button.active')
  const ready=()=>page.locator('body.quick-review[data-ready="true"]').waitFor({timeout:10000})
  await page.route(pattern,block)
  try{
    await page.goto(base+'?quick=1&id='+candidate.id+'&seat=0&tick=210&play=0')
    await ready()
    await active.waitFor({timeout:10000})
    check((await active.innerText()).includes('蒸馏 '+short),'list missing model')
    check((await page.locator('#title').innerText()).includes('蒸馏 '+short),'title missing model')
    await search.fill('蒸馏')
    const ids=await page.locator('#games button').evaluateAll(nodes=>nodes.map(n=>n.dataset.id))
    check(ids.includes(candidate.id)&&ids.every(id=>id.includes('-distill-')),'filter')
    await page.locator('#routes button').nth(1).click()
    await page.waitForFunction(()=>new URL(location.href).searchParams.get('seat')==='1')
    await ready()
    check(await page.locator('#seek').inputValue()==='210','lost tick')
    for(const width of [1440,820,390,320]){
      await page.setViewportSize({width,height:900})
      check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow at '+width)
    }
    await page.setViewportSize({width:1440,height:900})
    await search.fill(String(candidate.seed))
    await page.locator('#games [data-id="'+original+'"]').click()
    await page.waitForFunction(id=>new URL(location.href).searchParams.get('id')===id,original)
    await ready()
    check(!(await page.locator('#title').innerText()).includes('蒸馏'),'original mislabeled')
    check(!attempts.length,'client requests '+attempts)
    return {id:candidate.id,filtered:ids.length,clientRequests:attempts.length}
  }finally{
    await page.unroute(pattern,block)
  }
}
