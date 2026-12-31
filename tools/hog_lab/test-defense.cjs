const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path'),fs=require('node:fs')
const base=process.argv[2]||'http://127.0.0.1:8766/'
const output=path.resolve(__dirname,'../../output/playwright/hog26-lab')
fs.mkdirSync(output,{recursive:true})
async function checkMotion(page,ready,replay){
  const response=page.waitForResponse(r=>r.url()===base+'defend')
  await page.goto(base+'defense.html?seed=1841006058&seat=0&method=trained&best=all')
  await ready()
  const original=await (await response).json()
  // Observe the real draw calls, including after backwards seeks and seat changes.
  await page.evaluate(async()=>{
    const {Arena}=await import('/arena.js')
    const sprite=Arena.prototype.sprite,health=Arena.prototype.health
    Arena.prototype.sprite=function(meta,file,index,...args){
      window.draws?.push([file,index])
      return sprite.call(this,meta,file,index,...args)
    }
    Arena.prototype.health=function(x,y,side,level,hp,max,kind,...args){
      window.ranks?.push([kind,side,level])
      return health.call(this,x,y,side,level,hp,max,kind,...args)
    }
    window.sampleMotion=t=>{
      window.draws=[];window.ranks=[]
      const seek=document.getElementById('seek')
      seek.value=t
      seek.dispatchEvent(new Event('input'))
      return {draws:window.draws,ranks:window.ranks}
    }
  })
  const art=await page.evaluate(async()=>(await (await fetch('/data')).json()).art)
  const giant=art.units.units[art.units.types.indexOf('Giant')][0]
  const sheet=art.units.sheets[giant],file='/unit/'+giant+'.webp'
  assert.equal(sheet.actions.run9.length,30)
  assert.equal(sheet.timing.run9.fps,30)
  assert.ok(art.motion.hero.actions['attack01-180'])
  assert.ok(art.hud.bars.tower0)
  const sample=t=>page.evaluate(t=>window.sampleMotion(t),t)
  for(const seat of [0,1]){
    const run=seat?await replay('#seat'):original
    assert.equal(run.record.seat,seat)
    assert.deepEqual(run.wave,original.wave)
    assert.deepEqual(run.frames[0].hand,original.frames[0].hand)
    for(const key of ['unit_levels','king_levels','tower_levels'])assert.deepEqual(run[key],[16,16])
    const frames=await page.evaluate(()=>Array.from({length:40},(_,i)=>window.sampleMotion(i+21)))
    for(const [i,{draws}] of frames.entries()){
      const u=run.frames[i+21].units[0]
      const seq=Math.abs(u[9]/u[10])>Math.tan(Math.PI/16)?sheet.actions.run8:sheet.actions.run9
      assert.equal(draws.find(([src])=>src===file)?.[1],seq[Math.floor(i*1.5)%30],'walk tick '+(i+21))
    }
    const hit=await sample(157),shot=await sample(158)
    assert.equal(shot.ranks.filter(([k])=>k==='tower').length,6)
    assert.equal(shot.ranks.length,6+run.frames[158].units.length)
    assert.ok(shot.ranks.every(([,side,level])=>[0,1].includes(side)&&level===16))
    assert.equal(shot.draws.filter(([src,id])=>src==='/hud.png'&&id.endsWith('badge')).length,shot.ranks.length)
    const sk=art.motion.skeleton.actions.attack1
    assert.ok(hit.draws.some(([src,id])=>src==='/motion/skeleton.webp'&&id===sk.ids[sk.marker]))
    for(const [t,f] of run.frames.entries()){
      const shooter=f.units.find(u=>art.units.types[u[2]]==='MusketeerHero'&&u[11]===2)
      if(!shooter)continue
      const angle=Math.atan2(Math.abs(shooter[9]),shooter[10])*180/Math.PI
      const clip=art.motion.hero.actions['attack01-'+20*Math.round(angle/20)]
      const {draws}=await sample(t)
      assert.ok(draws.some(([src,id])=>src===art.heroFile&&id===clip.ids[clip.marker]),'muzzle tick '+t)
    }
    assert.deepEqual(await sample(158),shot)
    await page.screenshot({path:path.join(output,'giant-replay-'+seat+'.png')})
    const wait=await replay('[data-route=wait]')
    const tick=wait.hits.find(([,tower])=>tower<3)[0]
    const {draws}=await sample(tick)
    const punch=draws.find(([src])=>src===file)[1]
    assert.ok(Object.entries(sheet.actions).some(([k,ids])=>
      k.startsWith('attack')&&ids[sheet.timing[k].marker]===punch))
    await replay('[data-route=trained]')
  }
  console.log('Verified giant walk, melee and ranged action markers, levels, seek and seat changes')
}

async function checkReport(page,file){
  const {pathToFileURL}=require('node:url')
  const q=s=>page.locator(s)
  const rows=q('#lines tr')
  await page.goto(pathToFileURL(path.resolve(file)).href)
  const index=await page.request.post(base+'drills',{data:{examples:true}})
  assert.equal(index.status(),200)
  const samples=await index.json()
  for(const scope of ['all','1']){
    await q('[data-scope="'+scope+'"]').click()
    const records=await rows.evaluateAll(nodes=>nodes.map(r=>({
      seed:Number(r.dataset.seed),links:[...r.querySelectorAll('a')].map(a=>a.href)
    })))
    const chosen=samples.filter(s=>scope==='all'?s.demo:s.best)
    assert.equal(chosen.length,188)
    assert.deepEqual(records.map(r=>r.seed).sort(),chosen.map(s=>s.wave[0]).sort())
    for(const {seed,links} of records){
      assert.ok(links.length>=3)
      for(const link of links){
        const url=new URL(link),p=url.searchParams
        assert.equal(url.origin+url.pathname,base+'defense.html')
        if(p.has('best')){
          assert.equal(p.get('best'),scope)
          assert.equal(Number(p.get('seed')),seed)
        }else{
          const worst=samples.find(s=>s.stage===1&&s.wave[0]===Number(p.get('seed')))
          const here=chosen.find(s=>s.wave[0]===seed)
          assert.deepEqual(worst.wave[3].at(-1).slice(1,3),here.wave[3].at(-1).slice(1,3))
          assert.ok(worst.loss>0)
        }
      }
    }
    for(const [kind,key] of [['zero',s=>!s.loss],['complete',s=>s.complete],['leak',s=>s.loss],
      ['wait',s=>!s.cost],['robust',s=>s.robust]]){
      await q('#filter').selectOption(kind)
      assert.equal(await rows.count(),chosen.filter(key).length)
    }
    await q('#reset').click()
    for(const [form,n] of [['base',124],['ev1',46],['hero',18]]){
      await q('#form').selectOption(form)
      assert.equal(await rows.count(),n)
    }
    await q('#reset').click()
  }
  await q('[data-scope=all]').click()
  await q('#filter').selectOption('late')
  assert.equal(await rows.count(),samples.filter(s=>s.demo&&s.sensitive).length)
  await q('#search').fill('1841001950')
  assert.equal(await rows.count(),1)
  const popup=page.waitForEvent('popup')
  await rows.locator('a[href*="method=late"]').click()
  const replay=await popup
  try{
    await replay.waitForSelector('body[data-ready=true]')
    assert.match(await replay.locator('#summary').innerText(),/换边 · 塔损 612/)
  }finally{await replay.close()}
  await q('#reset').click()
  await q('#search').fill('皇家巨人 火枪手')
  assert.equal(await rows.count(),2)
  await rows.first().locator('summary').click()
  assert.match(await rows.first().innerText(),/火枪手 1153\/1153/)
  await q('#reset').click()
  const games=JSON.parse(await q('#games').textContent())
  assert.equal(Object.keys(games).length,188)
  const ordered=Object.values(games).flat()
  assert.equal(ordered.length,1880)
  const singles=new Map(samples.filter(r=>r.stage===1).map(r=>[r.wave[0],r]))
  assert.equal(new Set(ordered.map(g=>g.seed)).size,1880)
  for(const [key,group] of Object.entries(games)){
    assert.equal(group.length,10)
    for(const g of group){
      const game=singles.get(g.seed)
      assert.equal(key,game.wave[3].at(-1).slice(1,3).join(':'))
      assert.equal(game.loss,g.loss[g.seat])
      assert.equal(game.cost,g.cost)
      assert.equal(game.hp,Math.min(...g.hp))
      assert.equal(game.counter,Math.min(...g.counter))
    }
  }
  assert.equal(ordered.filter(g=>g.wider).length,398)
  assert.equal(ordered.filter(g=>g.improved).length,30)
  assert.equal(ordered.filter(g=>g.improved&&!Math.max(...g.wider.loss)).length,16)
  await q('#filter').selectOption('improved')
  await q('#search').fill('1841013660')
  assert.equal(await rows.count(),1)
  await rows.locator('.open-games').click()
  const deals=q('#groupRows tr')
  assert.equal(await deals.count(),10)
  assert.equal(await deals.first().getAttribute('data-seed'),'1841013660')
  assert.match(await deals.first().innerText(),/12586 \/ 12586/)
  assert.match(await deals.first().innerText(),/留费，不出牌/)
  assert.match(await deals.first().innerText(),/1.05 秒 加农炮 \(8, 10\)/)
  assert.match(await deals.first().innerText(),/3.15 秒 骷髅兵 \(3, 13\)/)
  const url=new URL(await deals.first().locator('a[href*="method=wider"]').getAttribute('href'))
  assert.equal(url.searchParams.get('seed'),'1841013660')
  assert.equal(url.searchParams.get('from'),'all')
  assert.equal(url.searchParams.has('best'),false)
  const nextReplay=page.waitForEvent('popup')
  await deals.first().locator('a[href*="method=wider"]').click()
  const expanded=await nextReplay
  try{
    await expanded.waitForSelector('body[data-ready=true]')
    assert.equal(await expanded.locator('#title').innerText(),'公主')
    assert.match(await expanded.locator('#summary').innerText(),/塔损 0/)
    assert.equal(await expanded.locator('#routes .active').getAttribute('data-route'),'wider')
    assert.match(await expanded.locator('[data-route=trained]').innerText(),/12586/)
    assert.equal(await expanded.locator('#ordinal').innerText(),'1 / 10')
  }finally{await expanded.close()}
  await q('#improvedOnly').check()
  assert.equal(await deals.count(),1)
  for(const width of [1440,1024,768,390,320]){
    await page.setViewportSize({width,height:850})
    assert.ok(await q('#group').evaluate(e=>e.scrollWidth<=e.clientWidth+1))
  }
  await page.keyboard.press('Escape')
  await q('#reset').click()
  await q('#search').fill('1841014966')
  await rows.locator('.open-games').click()
  const split=deals.locator('td.gain').first()
  assert.match(await split.innerText(),/原席多掉 69 点/)
  assert.match(await split.innerText(),/换边少掉 49 点/)
  await q('#closeGroup').click()
  await q('#reset').click()
  await q('[data-scope="1"]').click()
  await q('#search').fill('1841001664')
  await rows.locator('.open-games').click()
  assert.equal(await deals.count(),10)
  assert.ok(await q('#improvedOnly').isDisabled())
  assert.equal(await deals.locator('a[href*="from=1"]').count(),10)
  await q('#closeGroup').click()
  await q('[data-scope=all]').click()
  await q('#reset').click()
  for(const width of [1440,1101,1024,768,390,320]){
    await page.setViewportSize({width,height:900})
    assert.deepEqual(await page.evaluate(()=>[...document.querySelectorAll('body,td,input,select,button')]
      .filter(n=>n.scrollWidth>n.clientWidth+2).slice(0,5).map(n=>[n.tagName,n.id,n.innerText])),[])
    if([1440,390].includes(width))await page.screenshot({path:path.join(output,'report-'+width+'.png')})
  }
  await page.setViewportSize({width:1440,height:930})
  console.log('Verified offline report, 376 records, filters, replay URLs and six viewport widths')
  return JSON.parse(await q('#data').textContent())
}
async function main(){
  const browser=await chromium.launch({channel:'chrome',headless:true})
  try{
    const page=await browser.newPage({viewport:{width:1440,height:930}})
    page.setDefaultTimeout(45000)
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    page.on('requestfailed',r=>{if(r.failure().errorText!=='net::ERR_ABORTED')errors.push(r.url()+' '+r.failure().errorText)})
    page.on('response',r=>{if(!r.ok()&&r.status()!==304)errors.push(r.url()+' '+r.status())})
    page.on('request',r=>{if(/^http/.test(r.url())&&!r.url().startsWith(base))errors.push('external '+r.url())})
    const $=s=>page.locator(s)
    const shot=name=>page.screenshot({path:path.join(output,'defense-'+name+'.png')})
    async function ready(){
      await page.waitForSelector('body[data-ready=true]')
      await page.waitForSelector('#notice',{state:'hidden'})
    }
    async function replay(selector){
      const [res]=await Promise.all([
        page.waitForResponse(r=>r.url()===base+'defend'),$(selector).click()
      ])
      assert.equal(res.status(),200)
      await ready()
      return res.json()
    }
    async function layout(width,height){
      await page.setViewportSize({width,height})
      const bad=await page.evaluate(()=>({
        body:document.body.scrollWidth>window.innerWidth+1,
        clipped:[...document.querySelectorAll('#routes button,#moves button,.controls .row,#handbar,#scenarios,.file,#stages button,#scope button,#places button,#samples button,#turns button,#timingCheck,#timingCheck select,#validation,#inspect')].
          filter(e=>e.scrollWidth>e.clientWidth+2).map(e=>e.id||e.outerHTML.slice(0,120))
      }))
      assert.deepEqual(bad,{body:false,clipped:[]})
    }
    if(process.argv.includes('--motion')){
      await checkMotion(page,ready,replay)
      assert.deepEqual(errors,[])
      return
    }
    let report
    if(process.argv.includes('--report')){
      report=await checkReport(page,process.argv[process.argv.indexOf('--report')+1])
      assert.deepEqual(errors,[])
    }
    await page.goto(base+'defense.html?best=all')
    await ready()
    if(process.argv.includes('--all-cards')){
      for(const scope of ['all','1']){
        if(scope==='1'){
          await page.goto(base+'defense.html?best=1')
          await ready()
        }
        const seen=new Set()
        for(let n=1;n<=188;n++){
          if(n>1)await replay('#nextCard')
          const title=await $('#title').innerText()
          assert.equal(await $('#ordinal').innerText(),n+' / 188')
          assert.ok(!seen.has(title),title)
          seen.add(title)
          const url=new URL(page.url())
          assert.equal(url.searchParams.get('best'),scope)
          const seed=url.searchParams.get('seed')
          const first=Number(url.searchParams.get('seat'))
          await $('#jump').click()
          const clear=Number(await $('#seek').inputValue())
          const second=await replay('#seat')
          assert.equal(second.wave[0],Number(seed))
          assert.equal(second.record.seat,1-first)
          assert.equal(second.defence[first][8],clear)
          await $('#jump').click()
          assert.equal(Number(await $('#seek').inputValue()),second.defence[1-first][8])
          assert.equal(await $('#moves button').count(),second.events.length)
          assert.equal(await $('#survivors .guard').count(),second.defence[1-first][10].length)
          if(report){
            const row=report.find(r=>r.scope===scope&&r.seed===Number(seed))
            assert.equal(row.title,title)
            assert.deepEqual([row.key,row.form],second.wave[3].at(-1).slice(1,3))
            assert.deepEqual(row.loss,second.defence.map(r=>r[0]))
            assert.deepEqual(row.hp,second.defence.map(r=>r[3]))
            assert.deepEqual(row.counter,second.defence.map(r=>r[5]))
            assert.deepEqual((await $('#heldScore').innerText()).match(/\d+/g).map(Number),
              [10,row.held.zero,row.held.complete])
            if(row.worstUrl&&scope==='all'){
              await replay('#inspect')
              const current=new URL(page.url()).searchParams
              const expected=new URL(row.worstUrl).searchParams
              for(const key of ['seed','seat'])assert.equal(current.get(key),expected.get(key),title)
              assert.equal(await $('#title').innerText(),row.title)
              assert.equal(await $('#samples button').count(),10)
              const original=await replay('#inspect')
              assert.deepEqual(original.wave,second.wave)
              assert.equal(original.record.seat,1-first)
              assert.equal(await $('#ordinal').innerText(),n+' / 188')
            }
          }
          if(scope==='all'&&second.scores.previous){
            const earlier=await replay('[data-route=previous]')
            assert.deepEqual(earlier.wave,second.wave)
          }
          assert.deepEqual(errors,[])
          if(n%20===0||n===188)console.log(scope,n,'unique cards in both seats')
        }
        assert.ok(await $('#nextCard').isDisabled())
      }
      assert.deepEqual(errors,[])
      return
    }
    assert.equal(await $('#total').innerText(),'188 组')
    assert.match(await $('#routes [data-route=trained]').innerText(),/示范解法/)
    assert.equal(await $('#ordinal').innerText(),'1 / 188')
    const cards=$('#samples img')
    await page.waitForFunction(()=>document.querySelector('#samples img')?.naturalWidth>0)
    assert.equal(await cards.count(),20)
    assert.equal(await cards.last().evaluate(img=>!!img.src),false,'unseen gallery cards should not compete with replays')
    await cards.last().scrollIntoViewIfNeeded()
    await page.waitForFunction(()=>[...document.querySelectorAll('#samples img')].at(-1)?.naturalWidth>0)
    // The gallery is selected for quality. Only the ten held-out games of this
    // exact form count towards the figures alongside it.
    assert.match(await $('#details').innerText(),/留出 10 组.*零损 6.*三项达标 4/)
    assert.match(await $('#inspect').innerText(),/4410/)
    const poor=await replay('#inspect')
    assert.equal(poor.wave[0],1841014667)
    assert.equal(poor.scores.trained[poor.record.seat][0],4410)
    assert.equal(await $('#samples button').count(),10)
    assert.equal(await $('#ordinal').innerText(),'1 / 10')
    assert.equal(new URL(page.url()).searchParams.has('best'),false)
    const other=await replay('#nextCard')
    assert.notEqual(other.wave[0],poor.wave[0])
    assert.deepEqual(other.wave[3].at(-1).slice(1,3),['royal-giant','base'])
    await page.reload()
    await ready()
    assert.equal(await $('#ordinal').innerText(),'2 / 10')
    const restored=await replay('#inspect')
    assert.equal(restored.wave[0],1841014615)
    assert.equal(await $('#ordinal').innerText(),'1 / 188')
    await replay('#nextCard')
    assert.match(await $('#details').innerText(),/留出 10 组.*零损 4.*三项达标 4/)
    assert.equal(await $('#ordinal').innerText(),'2 / 188')
    const start=await replay('#priorCard')
    assert.equal(start.wave[3].at(-1)[1],'royal-giant')
    await replay('[data-route=standard]')
    await replay('[data-route=trained]')
    const againDemo=await replay('#seat')
    assert.deepEqual(againDemo.wave,start.wave)
    await $('#query').fill('哥布林钻机')
    const drill=await replay('#samples button:first-child')
    await replay('#inspect')
    const drillUrl=new URL(page.url())
    assert.equal(drillUrl.searchParams.get('seed'),'1841007261')
    assert.equal(drillUrl.searchParams.get('seat'),'1')
    assert.match(await $('#summary').innerText(),/换边 · 塔损 1232/)
    await replay('#seat')
    const returned=await replay('#inspect')
    assert.deepEqual(returned.wave,drill.wave)
    assert.equal(returned.record.seat,drill.record.seat)
    assert.equal(await $('#query').inputValue(),'哥布林钻机')
    assert.equal(await $('#ordinal').innerText(),'1 / 2')
    await $('#query').fill('蝙蝠')
    await replay('#samples button:first-child')
    const clean=await replay('#scope button[value="4"]')
    assert.match(await $('#details').innerText(),/留出 10 组.*零损 10.*三项达标 9/)
    assert.doesNotMatch(await $('#inspect').innerText(),/最高塔损/)
    await replay('#inspect')
    assert.deepEqual(await $('#samples button>b').allInnerTexts(),Array(10).fill('零损'))
    const backToHeld=await replay('#inspect')
    assert.deepEqual(backToHeld.wave,clean.wave)
    assert.equal(new URL(page.url()).searchParams.get('best'),'1')
    await $('#query').fill('')
    await replay('#scope button[value="5"]')
    for(const [form,n] of [['base',124],['hero',18],['ev1',46],['',188]]){
      const row=await replay('#forms button[value="'+form+'"]')
      assert.equal(await $('#total').innerText(),n+' 组')
      if(form)assert.equal(row.wave[3].at(-1)[2],form)
    }
    await $('#query').fill('皇家卫队')
    const recruits=await replay('#samples button:first-child')
    assert.deepEqual(recruits.scores.trained.map(v=>v[0]),[0,0])
    const heldOut=await replay('#scope button[value="4"]')
    assert.equal(heldOut.wave[3].at(-1)[1],'royal-recruits')
    assert.ok(heldOut.wave[0]%100>=60)
    assert.equal(new URL(page.url()).searchParams.get('best'),'1')
    await replay('#scope button[value="5"]')
    await page.reload()
    await ready()
    assert.match(await $('#title').innerText(),/皇家卫队/)
    assert.match(await $('#guide').innerText(),/不出牌/)
    assert.ok(await $('#moves').evaluate(e=>e.getBoundingClientRect().top<document.querySelector('#routes').getBoundingClientRect().top))
    await $('#jump').click()
    await shot('examples')
    for(const [w,h] of [[1366,768],[1140,825],[1024,768],[981,768],[980,768],[390,844],[360,740]]){
      await layout(w,h)
      if(w===390)await shot('examples-mobile')
    }
    await layout(1440,930)
    await $('#filterBy').selectOption('sensitive')
    const exact=await replay('#samples button:first-child')
    assert.equal(exact.delays.length,10)
    const n=exact.delays.findIndex(v=>v&&v.some((loss,i)=>loss>exact.scores.trained[i][0]))+1
    assert.ok(n>0)
    const loading=page.waitForResponse(r=>r.url()===base+'defend')
    await $('#late').selectOption(String(n))
    const late=await (await loading).json()
    await ready()
    assert.deepEqual(late.scores.late.map(s=>s[0]),exact.delays[n-1])
    assert.deepEqual(late.events.map(m=>m.t),exact.events.map(m=>m.side?m.t:m.t+n))
    assert.equal(new URL(page.url()).searchParams.get('delay'),String(n))
    await page.reload()
    await ready()
    assert.equal(await $('#late').inputValue(),String(n))
    const swappedLate=await replay('#seat')
    assert.deepEqual(swappedLate.scores.late,late.scores.late)
    await layout(360,740)
    await replay('[data-route=trained]')
    assert.equal(await $('#late').inputValue(),'0')
    await layout(1440,930)
    await $('#filterBy').selectOption('')
    await $('#query').fill('毒药')
    const wait=await replay('#samples button:first-child')
    assert.equal(wait.delays.length,0)
    assert.ok(await $('#timingCheck').isHidden())
    assert.match(await $('#guide').innerText(),/留费/)
    if(process.argv.includes('--gallery-only')){
      assert.deepEqual(errors,[])
      console.log('Verified examples and held-out gallery, forms, navigation, seat, receipts and mobile layout')
      return
    }
    await page.goto(base)
    const thumbs=$('#list img')
    await page.waitForFunction(()=>document.querySelector('#list img')?.naturalWidth>0)
    assert.equal(await thumbs.count(),188)
    assert.equal(await thumbs.last().evaluate(img=>!!img.src),false,'offscreen cards should not block navigation')
    await thumbs.last().scrollIntoViewIfNeeded()
    await page.waitForFunction(()=>[...document.querySelectorAll('#list img')].at(-1)?.naturalWidth>0)
    await $('a.defense-link').click()
    await ready()
    assert.match(await $('#title').innerText(),/皇家巨人/)
    assert.ok(await $('#routes button').count()>=5)
    const seed=new URL(page.url()).searchParams.get('seed')
    await $('#jump').click()
    const at=Number(await $('#seek').inputValue())
    assert.ok(at>21)
    await $('#back').click()
    assert.equal(Number(await $('#seek').inputValue()),at-1)
    await $('#forward').click()
    assert.equal(Number(await $('#seek').inputValue()),at)
    await $('#play').click()
    await page.waitForFunction(n=>+document.getElementById('seek').value>n,at)
    await $('#play').click()
    await $('#grid').click()
    await $('#moves button').first().click()
    assert.equal(await $('#seek').inputValue(),'0')
    await $('#jump').click()
    await shot('single')
    await $('#turns button').first().click()
    assert.equal(Number(await $('#seek').inputValue()),21)
    const hold=await replay('[data-route=block]')
    const hog=await replay('[data-route=blockhog]')
    assert.deepEqual(hold.events.at(-1),hog.events.at(-1))
    assert.equal(hog.events.at(-2).key,'hog-rider')
    assert.deepEqual(hog.targets.extra,hog.scores.blockhog.map((v,i)=>v[1]-hog.scores.block[i][1]))
    assert.match(await $('#explain').innerText(),/原席.*换边/)
    const swapped=await replay('#seat')
    assert.equal(swapped.record.seat,1)
    assert.deepEqual(swapped.wave,hog.wave)
    for(const route of ['first','control','wait','warmup','trained']){
      const a=await replay('[data-route='+route+']')
      assert.equal(a.wave[0],Number(seed))
    }
    await $('#edit').click()
    await $('#deck select').first().selectOption('7')
    await $('#mana').fill('9.3')
    await $('#cells input').first().fill('14')
    const edit=await replay('#changes .accent')
    assert.equal(edit.wave[1][0],7)
    assert.equal(edit.wave[2],9300)
    assert.equal(edit.wave[3][0][3],14)
    assert.equal(edit.wave[0],Number(seed))
    const before=await $('#summary').innerText()
    await page.reload()
    await ready()
    assert.equal(await $('#summary').innerText(),before)
    await $('#edit').click()
    const reset=await replay('#reset')
    assert.deepEqual(reset.wave,hog.wave)
    for(const filter of ['complete','robust','leakier']){
      await $('#filterBy').selectOption(filter)
      const item=await replay('#samples button:first-child')
      if(filter==='complete')assert.ok(item.defence.every(r=>r[0]===0&&r[4]>0&&r[5]>0))
      if(filter==='robust')assert.ok(item.scores.blockhog.every((r,i)=>
        r[0]<=item.scores.block[i][0]&&r[1]>item.scores.block[i][1]))
      if(filter==='leakier'){
        const loss=key=>item.scores[key].map(v=>v[0]).sort((a,b)=>b-a)
        const a=loss('trained'),b=loss('control')
        assert.ok(a[0]>b[0]||a[0]===b[0]&&a[1]>b[1])
      }
    }
    await $('#filterBy').selectOption('')
    await $('#filterBy').selectOption('varied')
    await $('#query').fill('1841014660')
    const original=await replay('#samples button:first-child')
    assert.equal(await $('#places button').count(),4)
    const adapt=await replay('#places button:last-child')
    assert.deepEqual(original.wave.slice(0,3),adapt.wave.slice(0,3))
    assert.deepEqual(adapt.wave[3][0].slice(3),[11,22])
    assert.deepEqual(adapt.scores.adapt,[[0,1735,7],[0,1735,7]])
    const copied=await replay('[data-route=fixed]')
    assert.deepEqual(copied.scores.fixed.map(r=>r[0]),[3920,3920])
    await page.reload()
    await ready()
    assert.equal(await $('#places .active').innerText(),'(11, 22)')
    assert.equal(await $('#routes .active').getAttribute('data-route'),'fixed')
    const again=await replay('#seat')
    assert.deepEqual(again.wave,adapt.wave)
    await replay('[data-route=adapt]')
    await shot('placement')
    await replay('#places button:first-child')
    await $('#query').fill('')
    await $('#filterBy').selectOption('')
    if(!process.argv.includes('--single')){
      await replay('#stages button[value="2"]')
      await $('#filterBy').selectOption('leak')
      await $('#query').fill('野猪骑士')
      const combo=await replay('#samples button:first-child')
      assert.ok(combo.wave[3].length>=2)
      assert.ok(combo.scores.control)
      assert.equal(await $('#turns button').count(),combo.wave[3].length)
      await $('#turns button').last().click()
      assert.equal(Number(await $('#seek').inputValue()),combo.wave[3].at(-1)[0]+21)
      assert.ok(combo.scores.wider,'Run after the stage 2 review has been published')
      const expanded=await replay('[data-route=wider]')
      assert.equal(await $('#turns button').count(),0)
      assert.ok(Math.max(...expanded.scores.wider.map(r=>r[0]))<=Math.max(...expanded.scores.trained.map(r=>r[0])))
      await $('#query').fill('')
      await $('#filterBy').selectOption('')
      const novel=await replay('#stages button[value="3"]')
      assert.ok(novel.wave[0]>=1842004800)
      assert.match(await $('#source').innerText(),/未见组合/)
      await $('#held').selectOption('1')
      const filtered=await replay('#samples button:first-child')
      assert.ok(filtered.wave[1].slice(0,4).includes(1))
      await $('#jump').click()
      await shot('combo')
    }
    for(const [w,h] of [[1366,768],[1024,768],[820,1180],[390,844],[360,740]]){
      await layout(w,h)
      if(w===390){
        await shot('mobile')
        await $('#edit').click()
        await shot('mobile-editor')
        assert.ok(await $('#editor').evaluate(e=>e.scrollWidth<=e.clientWidth+1))
        await $('#cancel').click()
        await replay('#seat')
      }
    }
    assert.deepEqual(errors,[])
    console.log('Verified defence viewer',seed,'desktop/tablet/mobile, playback, both seats, hand and cells, counterpush')
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
