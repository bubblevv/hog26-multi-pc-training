// Check the self-contained file offline in one browser. --video also renders the four highlights.
const {chromium}=require('playwright'), fs=require('node:fs'), path=require('node:path'),assert=require('node:assert/strict');
const {pathToFileURL}=require('node:url'),{spawn}=require('node:child_process'),{once}=require('node:events');
const out=path.resolve(__dirname,'../../output/hog_engine/hog26_distill_review_1229');
const shots=path.resolve(__dirname,'../../output/playwright');
fs.mkdirSync(shots,{recursive:true});
const url=pathToFileURL(path.join(out,'速猪蒸馏复盘.html')).href;
async function check(){
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:950}});
  const errors=[];
  page.on('pageerror',e=>{errors.push(String(e));console.error(String(e))});
  page.on('request',r=>{if(!r.url().startsWith('file:'))errors.push('nonlocal '+r.url())});
  page.setDefaultTimeout(7000);
  const $=s=>page.locator('#'+s),click=async name=>$(name).click();
  async function shot(name){await page.screenshot({path:path.join(shots,'distill-'+name+'.png')})}
  await page.goto(url+'?tick=107');
  assert.deepEqual(errors,[]);
  await shot('initial');
  const frame=async (n,file)=>{const payload=await page.evaluate(n=>{seek(n);return canvas.toDataURL().split(',')[1]},n);fs.writeFileSync(path.join(out,file),Buffer.from(payload,'base64'))}
  console.log(await page.evaluate(()=>[row.seed,seat,tick,document.title,db.rows.length,db.traces.length]));
  await frame(107,'左桥首锤.png');
  await click('back');assert.equal(await $('now').innerText(),'5.30 s');
  await click('step');await click('seat');
  assert.equal(await page.evaluate(()=>seat),1);
  assert.match(await $('result').innerText(),/1958/);
  await click('seat');await click('first');
  assert.equal(await $('now').innerText(),'1.05 s');
  await click('second');assert.equal(await $('now').innerText(),'1.10 s');
  await click('contact');assert.equal(await $('now').innerText(),'5.35 s');
  await click('clear');assert.equal(await $('now').innerText(),'8.35 s');
  await click('finish');await click('view');await shot('finish');await click('view');
  await click('reset');await page.waitForTimeout(280);await click('play');
  assert.ok(await page.evaluate(()=>tick>0&&!playing));
  await click('next');await click('prev');assert.equal(await page.evaluate(()=>row.seed),2026134006);
  await $('group').selectOption('fresh');assert.equal(await page.locator('#sample option').count(),104);
  await page.locator('#presets button').nth(3).click();await click('contact');
  await shot('delay');
  assert.equal(await $('now').innerText(),'7.80 s');
  await page.setViewportSize({width:393,height:852});await page.waitForTimeout(200);
  await shot('phone');assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await page.setViewportSize({width:1366,height:768});await page.waitForTimeout(200);
  await page.locator('#presets button').last().click();await click('second');await shot('giant');
  const checks = await page.evaluate(()=>{
    let n=0, overflow=0;
    const orig=ctx.fillText.bind(ctx);
    ctx.fillText=(s,x,y,...args)=>{
      const w=ctx.measureText(s).width;
      const left=x+ctx.getTransform().e-(ctx.textAlign==='right'?w:ctx.textAlign==='center'?w/2:0);
      if(left<0||left+w>canvas.width)overflow++;
      orig(s,x,y,...args);
    };
    for(const r of db.rows)for(seat=0;seat<=1;seat++){
      loadRow(r);
      for(const t of [1,21,80,Math.max(...runs.map(v=>v.clear)),last])draw(t);
      for(const [i,run] of runs.entries()){
        const side=r.sides[i];
        if(damage(run,last,false)!==side.loss[seat]||damage(run,last,true)!==side.gain[seat])throw new Error('tower '+r.seed);
        if(run.events.filter(e=>!e.side).reduce((a,e)=>a+e.cost,0)!==side.cost)throw new Error('cost');
        n++;
      }
    }
    ctx.fillText=orig;
    if(overflow)throw new Error('text overflow '+overflow);
    seat=0;loadRow(choose('archive',2026134006),107);return n;
  });
  console.log({checks,errors});
  assert.equal(checks,580);assert.deepEqual(errors,[]);
  if(process.argv.includes('--video')){
    const output=path.join(out,'速猪蒸馏对照.mp4');
    const ff=spawn('ffmpeg',['-hide_banner','-loglevel','error','-y','-f','image2pipe','-c:v','mjpeg','-framerate','20','-i','pipe:0','-an','-c:v','libx264','-threads','4','-crf','16','-pix_fmt','yuv420p','-movflags','+faststart',output],{stdio:['pipe','inherit','inherit'],windowsHide:true});
    const done=once(ff,'close');let count=0;
    try{
      for(const [kind,seed,lag,stop] of [['archive',2026134006,0,171],['archive',2026135006,0,160],['delay',2026134006,2,172],['giant',1841006269,0,210]]){
        await page.evaluate(([kind,seed,lag])=>{seat=0;loadRow(choose(kind,seed,lag))},[kind,seed,lag]);
        const strikes=await page.evaluate(()=>[...runs.flatMap(r=>r.hits.filter(h=>h[1]<3).map(h=>h[0])),...row.sides[1].plan.map(m=>m[0])]);
        const frames=[];
        for(let i=0;i<=stop;i++)frames.push([i, i===0?14:strikes.includes(i)?13:1]);
        frames.push([stop,20],[9999,50]);
        for(const [t,reps] of frames){
          const payload=await page.evaluate(t=>{draw(t);return canvas.toDataURL('image/jpeg',.96).split(',')[1]},t);
          const b=Buffer.from(payload,'base64');
          for(let i=0;i<reps;i++){if(!ff.stdin.write(b))await once(ff.stdin,'drain');count++}
        }
        console.log('video',kind,seed,count);
      }
    }finally{ff.stdin.end()}
    assert.equal((await done)[0],0);
  }
 }finally{await browser.close()}
}
check().catch(e=>{console.error(e);process.exitCode=1});
