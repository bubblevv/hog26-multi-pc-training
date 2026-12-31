// One headless browser for the entire gallery and the battle hero sheets.
const {chromium}=require('playwright')
const path=require('node:path'), fs=require('node:fs'), {pathToFileURL}=require('node:url')
const {createHash}=require('node:crypto')
const assert=require('node:assert/strict')
const root=path.resolve(__dirname,'../../output/hog_engine/null_royale_1228')
const evidence=path.resolve(__dirname,'../../output/playwright/null-1228')
const hash=data=>createHash('sha256').update(data).digest('hex')
const hero=path.join(root,'art2d/hero')
async function run(){
  fs.mkdirSync(evidence,{recursive:true})
  fs.mkdirSync(hero,{recursive:true})
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--enable-unsafe-swiftshader']})
  try {
    const page=await browser.newPage({viewport:{width:1366,height:850}})
    const errors=[]
    page.on('pageerror',e=>{errors.push(e.message);console.error(e.message)})
    page.on('console',e=>{if(e.type()==='error')console.log(e.text().slice(0,220))})
    await page.goto(pathToFileURL(path.join(root,'models.html')).href)
    await page.waitForFunction(()=>window.studio?.ready,null,{timeout:12000})
    const state=()=>page.evaluate(()=>window.studio.state)
    console.log(await state())
    await page.getByRole('button',{name:'暂停'}).click()
    const pic=await page.locator('#stage').screenshot({type:'jpeg',quality:95})
    fs.writeFileSync(path.join(root,'model-preview.jpg'),pic)
    await page.screenshot({path:path.join(evidence,'models.png')})
    const before=await state()
    await page.mouse.move(275,260)
    await page.mouse.down();await page.mouse.move(350,275);await page.mouse.up()
    assert.notEqual(before.yaw,(await state()).yaw)
    await page.getByRole('button',{name:'复位'}).click()
    assert.equal(before.yaw,(await state()).yaw)
    await page.getByRole('button',{name:'攻击'}).click()
    await page.waitForFunction(()=>window.studio.state.time>.08)
    assert.equal((await state()).clip,'attack')
    let report=[]
    const catalog=JSON.parse(fs.readFileSync(path.join(root,'models/catalog.json')))
    const heroIndex=catalog.findIndex(x=>x.file==='hero-musketeer-battle.glb')
    for(let i=0;i<catalog.length;i++){
      await page.locator('#select').selectOption(String(i))
      await page.waitForFunction(i=>document.querySelector('#title').textContent===document.querySelector('#select').options[i].text.split(' · ')[0],i)
      const current=await state()
      const rows=await page.evaluate(async()=>{
        const c=document.querySelector('#gl')
        const sample=document.createElement('canvas')
        sample.width=120;sample.height=90
        const ctx=sample.getContext('2d',{willReadFrequently:true})
        const frames=[]
        function capture(){
          ctx.clearRect(0,0,120,90);ctx.drawImage(c,0,0,120,90)
          let count=0, total=0
          const d=ctx.getImageData(0,0,120,90).data
          for(let j=3;j<d.length;j+=4)if(d[j]>80){
            count++;total+=d[j-3]+d[j-2]+d[j-1]
          }
          return {count,total}
        }
        const s=window.studio
        if(!s.state.clips.length)return [{name:'static',...capture()}]
        for(const name of s.state.clips){
          s.select(name);s.play(false)
          const a=capture()
          const input=document.querySelector('#seek')
          input.value=425;input.dispatchEvent(new Event('input'))
          const b=capture()
          frames.push({name,...a,second:b})
        }
        return frames
      })
      console.log(current.name,rows.map(v=>v.count).join(' '))
      for(const r of rows){
        assert(r.count>5 || r.second?.count>5,JSON.stringify(r))
        if(r.second)assert.notEqual(r.total,r.second.total,r.name)
      }
      report.push({file:current.name,rows})
      if(i<5||i===heroIndex){
        await page.evaluate(()=>{window.studio.select('walk');window.studio.play(false)})
        await page.locator('#gl').screenshot({path:path.join(evidence,'rig-'+i+'.png')})
      }
    }
    assert.equal(report.slice(0,5).reduce((n,x)=>n+x.rows.length,0),38)
    assert.equal(report[heroIndex].rows.length,6)
    assert.deepEqual(errors,[])
    fs.writeFileSync(path.join(root,'audit/gallery-check.json'),JSON.stringify(report,null,2))
    if(process.argv.includes('--bake')){
      await page.evaluate(i=>window.studio.load(i),heroIndex)
      const src=catalog[heroIndex]
      const used={}
      for(const clip of ['walk','attack01','idle','drop']){
        const c=src.clips.find(x=>x.name===clip)
        const n=clip==='idle'?1:c.frames-1
        await page.evaluate(clip=>{window.studio.select(clip);window.studio.play(false)},clip)
        const angles=clip==='drop'?[0]:[0,20,40,60,80]
        for(const degrees of angles){
          const key=clip+'-'+degrees
          used[key]={n,duration:c.seconds}
          for(let i=0;i<n;i++){
            const png=await page.evaluate(([angle,f])=>window.studio.bake(angle,f),[Math.PI+degrees*Math.PI/180,i/n])
            const bytes=Buffer.from(png,'base64')
            if(bytes.length<1800)throw Error('Empty sprite '+key+' '+i)
            fs.writeFileSync(path.join(hero,key+'-'+i+'.png'),bytes)
          }
        }
        console.log('Rendered',clip,n*angles.length)
      }
      fs.writeFileSync(path.join(hero,'index.json'),JSON.stringify({source:src.sha256,used},null,2))
    }
    await page.setViewportSize({width:390,height:820})
    await page.evaluate(()=>window.studio.load(0))
    await page.screenshot({path:path.join(evidence,'gallery-mobile.png'),fullPage:true})
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    if(process.argv.includes('--video'))await require('./showcase.cjs')(page,root)
    assert.deepEqual(errors,[])
    console.log('PASS',catalog.length,'models, 38 clips plus 6 LOD1 tracks, drag, reset, playback, phone, poster',hash(pic))
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
