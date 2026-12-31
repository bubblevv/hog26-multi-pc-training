// Exercise the shared instruction player only. Never open a rendered session.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs'),path=require('node:path')
const base=process.argv[2]||'http://127.0.0.1:8776'
const folder=path.resolve(__dirname,'../../output/hog_engine/hog26_tactics_1230/v17/fresh')
const cases=fs.readdirSync(folder).filter(f=>f.endsWith('-published.json'))
const read=name=>JSON.parse(fs.readFileSync(path.join(folder,name),'utf8'))

async function check(){
  assert(cases.length,'先生成并独立复算换第六张的对局')
  const browser=await chromium.launch({channel:'chrome',headless:true})
  try{
    const page=await browser.newPage({viewport:{width:1440,height:930}})
    const errors=[]
    page.on('pageerror',error=>errors.push(error.message))
    page.on('response',r=>{if(!r.ok()&&r.status()!==304)errors.push(r.url()+' '+r.status())})
    page.on('request',r=>{
      if(/^http/.test(r.url())&&(!r.url().startsWith(base+'/')||
          /\/matches\/(new|native|render|prepare)/.test(r.url())))errors.push(r.url())
    })
    page.setDefaultTimeout(18000)
    const $=selector=>page.locator(selector)
    const ready=async(id,seat,tick)=>{
      await page.waitForFunction(({id,seat,tick})=>{
        const p=new URL(location.href).searchParams
        return document.body.dataset.ready==='true'&&p.get('id')===id&&Number(p.get('seat'))===seat&&
          Number(p.get('tick'))===tick&&p.get('play')==='0'&&p.get('quick')==='1'&&
          p.get('collection')==='branches'
      },{id,seat,tick})
      assert.equal(await $('#group').inputValue(),'branches')
      assert(await $('#compareDraw').isVisible())
    }
    let checked=0
    for(const file of cases){
      const ids=read(file)
      for(const lane of [0,1]){
        const seeds=Object.keys(ids).filter(s=>Math.floor(s/1000)%10===lane).sort()
        if(!seeds.length)continue
        assert.equal(seeds.length,3)
        const r=read('test/'+seeds[0]+'.json'),initial=ids[seeds[0]].new[0]
        const tick=r.results.new.plan.at(-1)?.[0]||40
        await page.setViewportSize(lane?{width:390,height:844}:{width:1440,height:930})
        await page.goto(base+'/matches?collection=branches&quick=1&id='+initial+'&seat=1&tick='+tick+'&play=0')
        await ready(initial,1,tick)
        const snapshot=await $('body').ariaSnapshot()
        for(const label of ['换第六张','看旧策略','对照不补牌','回原席'])assert(snapshot.includes(label),label)
        for(const seed of seeds){
          const data=read('test/'+seed+'.json')
          await ready(ids[seed].new[0],1,tick)
          const hp=data.results.new.pair[1].hp.slice(0,3)
          const loss=7728+4858*2-hp.reduce((a,b)=>a+b)
          assert((await $('#summary').innerText()).includes('本波塔损 '+loss+' '))
          const note=await $('#explain').innerText()
          if(data.results.new.plan.some(m=>m[2]===data.order[0][5]))assert(note.includes('打出第一张后才看到'))
          await $('#compareDraw').click()
        }
        await ready(initial,1,tick)
        await $('#seat').click()
        await ready(initial,0,tick)
        await $('#comparePrior').click()
        await ready(ids[seeds[0]].old[0],0,tick)
        await $('#compareDraw').click()
        await ready(ids[seeds[1]].old[0],0,tick)
        await $('#compareLesson').click()
        await ready(ids[seeds[1]].old[1],0,tick)
        await $('#compareDraw').click()
        await ready(ids[seeds[2]].old[1],0,tick)
        await $('#comparePrior').click()
        await ready(ids[seeds[2]].new[1],0,tick)
        await $('#compareLesson').click()
        await ready(ids[seeds[2]].new[0],0,tick)
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
        console.log('verified',initial,'tick',tick)
        checked++
      }
    }
    assert(checked>0)
    assert.deepEqual(errors,[])
    console.log('verified triples',checked)
  }finally{
    await browser.close()
  }
}
check().catch(error=>{console.error(error);process.exitCode=1})
