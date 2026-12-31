// Render and verify the directly-openable HTML without any HTTP service.
const {chromium}=require('playwright'), fs=require('node:fs'), path=require('node:path')
const {pathToFileURL}=require('node:url'),assert=require('node:assert/strict')
const {spawn}=require('node:child_process'),{once}=require('node:events')
const root=path.resolve(__dirname,'../../output/hog_engine/null_royale_1228')
const evidence=path.resolve(__dirname,'../../output/playwright/null-1228')
async function frame(page,mode,t,zoom=false){
  return Buffer.from(await page.evaluate(([mode,t,zoom])=>{
    window.review.paint(mode,t,zoom)
    return document.querySelector('#stage').toDataURL('image/jpeg',.959).split(',')[1]
  },[mode,t,zoom]),'base64')
}
async function video(page,name,modes){
  const file=path.join(root,name+'.partial.mp4')
  const proc=spawn('ffmpeg',['-y','-hide_banner','-loglevel','error','-framerate','20','-f','image2pipe',
    '-vcodec','mjpeg','-i','pipe:0','-c:v','libx264','-threads','5','-preset','fast','-crf','16',
    '-pix_fmt','yuv420p','-movflags','+faststart','-an',file],{windowsHide:true,stdio:['pipe','inherit','inherit']})
  const closed=once(proc,'close')
  let total=0
  const chapters=[]
  try{
    for(const mode of modes){
      const end=await page.evaluate(mode=>review.configs[mode].end,mode)
      const start=total
      for(let t=90;t<=end;t++){
        const slow=mode==='equal'&&t>=355
        const jpg=await frame(page,mode,t,mode==='equal'&&t>=315)
        const n=t===end?65:slow?6:1
        for(let j=0;j<n;j++){
          if(!proc.stdin.write(jpg))await once(proc.stdin,'drain')
          total++
        }
      }
      chapters.push({mode,start:start/20,end:total/20,steps:end-89})
      console.log(name,mode,total,'frames',total/20,'s')
    }
  }finally{proc.stdin.end()}
  assert.equal((await closed)[0],0)
  fs.renameSync(file,path.join(root,name+'.mp4'))
  return {name,total,chapters}
}
async function main(){
  fs.mkdirSync(evidence,{recursive:true})
  const browser=await chromium.launch({channel:'chrome',headless:true})
  try{
    const page=await browser.newPage({viewport:{width:1440,height:940}})
    const errors=[],requests=[]
    page.on('pageerror',e=>{errors.push(e.message);console.error(e.message)})
    page.on('request',r=>{if(/^https?:/.test(r.url()))requests.push(r.url())})
    page.on('console',e=>{if(e.type()==='error')console.error(e.text().slice(0,280))})
    await page.goto(pathToFileURL(path.join(root,'battle.html')).href)
    await page.waitForFunction(()=>window.review,null,{timeout:8000})
    const state=()=>page.evaluate(()=>window.review.state)
    const score=()=>page.evaluate(()=>{
      const d=document.querySelector('#stage').getContext('2d').getImageData(20,80,539,847).data
      let green=0,blue=0,red=0,checksum=0
      for(let i=0;i<d.length;i+=4){
        let [r,g,b]=[d[i],d[i+1],d[i+2]]
        green+=g>r&&g>b&&g>110;red+=r>150&&g<110&&b<110;blue+=b>160&&r<95
        checksum=(checksum*31+r*3+g*13+b*17)>>>0
      }
      return {green,red,blue,checksum}
    })
    const colors=await score()
    console.log('initial board',colors)
    assert(colors.green>70000&&colors.red>200&&colors.blue>300)
    const sync=await page.evaluate(()=>review.sync)
    const models=JSON.parse(fs.readFileSync(path.join(root,'models/catalog.json')))
    assert.equal(sync?.hero,models.find(x=>x.file==='hero-musketeer-battle.glb').sha256)
    assert.deepEqual(sync.markers,{musketeer:14,'royal-giant':2,tower:26})
    assert.deepEqual(sync.launches.auto.musketeer,[208,228,248,268,288])
    assert.deepEqual(sync.launches.auto['ice-spirit'],[194])
    assert.deepEqual(sync.launches.frontPair['royal-giant'],[251,287,359])
    assert.deepEqual(sync.launches.rearPair['royal-giant'],[267,303])
    assert.deepEqual(sync.launches.frontPair.cannon,[237,257,277])
    assert.deepEqual(sync.launches.frontPair.tower,[241,257,273,289,305,321,337,353])
    const aligned=await page.evaluate(()=>review.checkPoses())
    assert.equal(aligned.mismatches,0)
    assert(aligned.checked>100)
    console.log('PASS battle GLB, facing and launch markers',aligned)
    const button=name=>page.getByRole('button',{name,exact:true})
    await page.screenshot({path:path.join(evidence,'defense.png')})
    await button('播放').click()
    await page.waitForFunction(()=>review.state.playing&&review.state.cursor>99)
    await button('暂停').click()
    const pos=await state()
    assert(!pos.playing&&pos.cursor>=99&&pos.cursor<200)
    assert.notEqual((await score()).checksum,colors.checksum)
    await button('下一帧').click()
    assert.equal((await state()).cursor,pos.cursor+1)
    await button('上一帧').click()
    assert.equal((await state()).cursor,pos.cursor)
    const checks={}
    for(const [mode,title,end] of [['auto','模型出牌',370],['equal','同费换位',365],['single','单炮全程',620]]){
      await button(title).click()
      assert.deepEqual(await state(),{mode,cursor:90,playing:false,zoom:false})
      await page.locator('#seek').press('End')
      assert.equal((await state()).cursor,end)
      checks[mode]=await score()
      await button('重播').click()
      await page.waitForFunction(()=>review.state.cursor>92&&review.state.cursor<150)
      await button('暂停').click()
      await button('左桥近景').click()
      assert((await state()).zoom)
    }
    const laneResults=JSON.parse(fs.readFileSync(path.join(root,'audit/lane-results.json')))
    await button('换路试解').click()
    const pick=(id,value)=>page.locator('#'+id).selectOption(String(value))
    const scrub=t=>page.locator('#seek').evaluate((el,t)=>{
      el.value=t-90;el.dispatchEvent(new Event('input'))
    },t)
    const differences=new Set()
    for(const cell of [3,8,14]){
      for(const gun of [19,20,22,23]){
        await scrub(205)
        await pick('lane',cell)
        await pick('gun',gun)
        assert.equal((await state()).cursor,205)
        const a=laneResults['lane-'+cell+'-'+gun+'-8']
        const b=laneResults['lane-'+cell+'-'+gun+'-11']
        assert.equal(a.musketeer_targets_rg,cell!==14)
        assert.equal(b.musketeer_targets_rg,cell===14)
        assert.equal(Math.max(a.enemy_tower_loss,b.enemy_tower_loss),1735)
        assert.equal(Math.min(a.enemy_tower_loss,b.enemy_tower_loss),0)
        assert.ok(a.paired&&b.paired)
        assert.deepEqual(a.placements.slice(0,2),b.placements.slice(0,2))
        const selected=await page.evaluate(()=>review.configs.lane.keys)
        assert.deepEqual(selected,['lane-'+cell+'-'+gun+'-8','lane-'+cell+'-'+gun+'-11'])
        differences.add((await score()).checksum)
        await button(cell===14?'右桥近景':'左桥近景').click()
        assert.equal((await state()).zoom,true)
        await button('查看全场').click()
        await page.locator('#seek').press('End')
        assert.equal((await state()).cursor,Math.max(a.end,b.end))
      }
    }
    assert.equal(differences.size,12)
    console.log('PASS 12 lane and cannon comparisons, both positions, playback time and zoom')
    await pick('lane',3)
    await pick('gun',19)
    await scrub(360)
    await page.screenshot({path:path.join(evidence,'lanes.png')})
    fs.writeFileSync(path.join(root,'lanes.jpg'),await frame(page,'lane',360))
    await button('最后一发').click()
    await page.waitForFunction(()=>review.state.cursor===365&&!review.state.playing)
    assert((await state()).zoom&&(await state()).mode==='equal')
    await page.screenshot({path:path.join(evidence,'last-hit.png')})
    assert.deepEqual(errors,[])
    assert.deepEqual(requests,[])
    const stills=[['auto',215,false,'preview'],['equal',364,true,'in-flight'],['equal',365,true,'impact'],['single',620,false,'cannon-end']]
    for(const [mode,t,zoom,name] of stills)fs.writeFileSync(path.join(root,name+'.jpg'),await frame(page,mode,t,zoom))
    await page.setViewportSize({width:390,height:844})
    await button('模型出牌').click()
    await page.screenshot({path:path.join(evidence,'defense-mobile.png'),fullPage:true})
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    console.log('PASS click, play, pause, step, scrub, replays, last shot, mobile width, offline')
    const videos=[]
    if(process.argv.includes('--video')){
      videos.push(await video(page,'defense',['auto','equal']))
      videos.push(await video(page,'cannon',['single']))
      videos.push(await video(page,'lanes',['lane']))
      fs.writeFileSync(path.join(root,'audit/videos.json'),JSON.stringify(videos,null,2))
    }
    assert.deepEqual(errors,[])
    fs.writeFileSync(path.join(root,'audit/player-check.json'),JSON.stringify({colors,checks,sync,aligned,laneComparisons:differences.size,errors,requests},null,2))
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
