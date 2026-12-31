// Open an unpacked bundle directly from disk in one offline Chrome session.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {pathToFileURL}=require('node:url')
const {chromium}=require('playwright')
const dir=path.resolve(process.argv[2] || path.join(__dirname,'../../output/hog_engine/null_royale_1228'))
const report=path.resolve(__dirname,'../../output/playwright/null-1228')
const index=pathToFileURL(path.join(dir,'index.html')).href
const json=name=>JSON.parse(fs.readFileSync(path.join(dir,name)))
const videos=json('audit/video-check.json')
const routes=json('audit/lane-results.json')

async function main(){
  fs.mkdirSync(report,{recursive:true})
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--enable-unsafe-swiftshader']})
  try{
    const ctx=await browser.newContext({offline:true,viewport:{width:1440,height:940}})
    const page=await ctx.newPage()
    const failures=[]
    ctx.on('request',r=>{if(/^https?:/.test(r.url()))failures.push(r.url())})
    page.on('pageerror',e=>failures.push(e.message))
    page.on('requestfailed',r=>{
      if(r.failure().errorText!=='net::ERR_ABORTED')failures.push([r.url().slice(0,140),r.failure()])
    })
    page.setDefaultTimeout(12000)
    const fit=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    const shot=name=>page.screenshot({path:path.join(report,name+'.png'),fullPage:true})
    const click=selector=>page.locator(selector).click()
    await page.goto(index)
    await page.waitForFunction(()=>document.querySelector('video').readyState>=1)
    assert(await page.evaluate(()=>Array.from(document.images).every(i=>i.complete&&i.naturalWidth>500)))
    await fit()
    await shot('index')
    for(const width of [1280,990,820,390,320]){
      await page.setViewportSize({width,height:width===1280?720:844})
      await fit()
      if(width===390)await shot('index-mobile')
    }
    await page.setViewportSize({width:1440,height:940})
    async function clip(link,name,offset){
      await click(link)
      await page.waitForFunction(([file,at])=>{
        const v=document.querySelector('video')
        return v.currentSrc.endsWith('/'+file+'.mp4')&&v.readyState>=2&&!v.paused&&v.currentTime>at+.12
      },[name,offset])
      const info=await page.evaluate(()=>{
        const v=document.querySelector('video')
        v.pause()
        return [v.duration,v.videoWidth,v.videoHeight,v.currentTime,document.querySelector('#error').hidden,
          document.querySelector('.clip[aria-current=true]').getAttribute('href')]
      })
      assert(Math.abs(videos[name].seconds-info[0])<.03)
      assert.deepEqual(info.slice(1,3),[1600,name==='models'?900:1000])
      assert(info[3]>=offset&&info[3]-offset<2)
      assert.deepEqual(info.slice(4),[true,name+'.mp4'])
      console.log('PASS playback',name,offset,info[3])
    }
    for(const name of ['defense','models','cannon','lanes'])await clip('.clip[href="'+name+'.mp4"]',name,0)
    for(const at of [17.25,30.5,0])await clip('[data-at="'+at+'"]','defense',at)
    const openBattle=async selector=>{
      await click(selector)
      await page.waitForFunction(()=>window.review && document.getElementById('poster').hidden)
      return page.evaluate(()=>review.state)
    }
    const home=async()=>{
      await click('a[href="index.html"]')
      await page.waitForURL(index)
    }
    assert.deepEqual(await openBattle('.key a'),{mode:'equal',cursor:364,playing:false,zoom:true})
    const pixels=()=>page.locator('#stage').screenshot()
    const before=await pixels()
    await click('#next')
    assert.equal(await page.evaluate(()=>review.state.cursor),365)
    assert(!before.equals(await pixels()))
    await click('#prev')
    assert(before.equals(await pixels()))
    const aligned=await page.evaluate(()=>review.checkPoses())
    assert.deepEqual(aligned,{checked:853,mismatches:0})
    await click('#late')
    await page.waitForFunction(()=>review.state.cursor===365&&!review.state.playing)
    console.log('PASS last shell on 364, impact on 365, step back and slow replay',aligned)
    await home()
    assert.equal(await page.locator('tbody tr').count(),12)
    const seen=new Set()
    for(let i=1;i<=12;i++){
      const row='tbody tr:nth-child('+i+')'
      const cols=await page.locator(row+' td').allTextContents()
      assert.deepEqual(await openBattle(row+' a'),{mode:'lane',cursor:90,playing:false,zoom:false})
      const keys=await page.evaluate(()=>review.configs.lane.keys)
      for(const [j,key] of keys.entries()){
        assert(!seen.has(key)&&routes[key].paired)
        seen.add(key)
        const {loss,enemy_tower_loss}=routes[key]
        assert.equal(cols[1+j].replaceAll(',',''),loss+' / '+enemy_tower_loss)
      }
      await click('#play')
      await page.waitForFunction(()=>review.state.playing&&review.state.cursor>92)
      await click('#play')
      await home()
    }
    assert.equal(seen.size,24)
    console.log('PASS 12 comparison links, 24 saved outcomes, play and pause')
    await click('a[href*="models.html?model="]')
    await page.waitForFunction(()=>window.studio?.ready)
    assert.equal(await page.evaluate(()=>studio.state.name),'hero-musketeer-battle.glb')
    const models=json('models/catalog.json')
    let count=0
    for(let i=0;i<models.length;i++){
      const m=models[i]
      await page.locator('#select').selectOption(String(i))
      await page.waitForFunction(file=>studio.state.name===file,m.file)
      assert.equal(await page.locator('#download').getAttribute('href'),'models/'+m.file)
      const result=await page.evaluate(()=>{
        const stage=document.querySelector('#gl')
        const test=document.createElement('canvas')
        test.width=144;test.height=100
        const c=test.getContext('2d',{willReadFrequently:true})
        function sample(){
          c.clearRect(0,0,144,100)
          c.drawImage(stage,0,0,144,100)
          return c.getImageData(0,0,144,100).data.reduce((v,x,i)=>v+(i%4===3?x:0),0)
        }
        const clips=studio.state.clips
        if(!clips.length)return sample()>0
        return clips.every(k=>{
          studio.select(k);studio.play(false)
          const start=sample(), seek=document.getElementById('seek')
          seek.value='425';seek.dispatchEvent(new Event('input'))
          return sample()!==start
        })
      })
      assert(result,m.file)
      count+=m.clips.length
    }
    assert.equal(count,44)
    await home()
    assert.deepEqual(failures,[])
    console.log('PASS',models.length,'models and',count,'clips, no HTTP requests or page errors')
    await ctx.close()
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
