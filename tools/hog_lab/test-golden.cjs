// Offline report interaction checks. Reuse one headless browser for all widths.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path'),fs=require('node:fs')
const {pathToFileURL}=require('node:url')
const file=process.argv[2]||'output/hog_engine/hog26_defense_golden_1229/黄金落点与解牌.html'
const out=path.resolve('output/playwright/hog26-lab')
fs.mkdirSync(out,{recursive:true})
async function check(){
  const browser=await chromium.launch({channel:'chrome',headless:true})
  try {
    const page=await browser.newPage()
    const errors=[]
    page.on('pageerror',err=>errors.push(err.message))
    await page.goto(pathToFileURL(path.resolve(file)).href)
    assert.equal(await page.locator('#card option').count(),124)
    assert.equal(await page.locator('#points button').count(),6)
    assert.equal(await page.locator('#field .test').count(),4)
    assert.match(await page.innerText('#facts'),/1689/)
    assert.match(await page.innerText('#detail'),/省 4 费/)
    await page.click('summary')
    assert.equal(await page.locator('table:visible').count(),2)
    await page.click('summary')
    await page.screenshot({path:path.join(out,'golden-desktop.png'),fullPage:true})
    await page.locator('#field .test').first().click()
    assert.equal(await page.locator('#deals button').count(),0)
    await page.locator('#points button').first().click()
    const seed=await page.innerText('#seed')
    await page.locator('#deals button').nth(1).click()
    assert.notEqual(await page.innerText('#seed'),seed)
    assert.equal(await page.locator('.hand span').count(),4)
    assert.equal(await page.locator('table:visible tr').count(),3)
    await page.fill('#find','皇家野猪')
    await page.selectOption('#card','royal-hogs')
    await page.locator('#points button').nth(2).click()
    assert.match(await page.innerText('#facts'),/265/)
    await page.fill('#find','')
    await page.selectOption('#card','goblin-drill')
    await page.selectOption('#form','ev1')
    assert.match(await page.innerText('#enemy'),/觉醒/)
    await page.selectOption('#card','barbarian-hut')
    assert.match(await page.innerText('#source'),/无真人样本/)
    if(await page.isVisible('#mode')){
      await page.click('#mode')
      assert.equal(await page.locator('#card option').count(),8)
      await page.selectOption('#card','hog-rider')
      for(const button of await page.locator('#points button').all()){
        await button.click()
        assert.equal(await page.locator('#deals button').count(),2)
        await page.click('summary')
        assert.equal(await page.locator('table:visible').count(),2)
      }
      await page.click('#mode')
    }
    await page.selectOption('#card','giant')
    for(const width of [768,390,320]){
      await page.setViewportSize({width,height:850})
      const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth)
      assert.equal(overflow,0)
      if(width===390)await page.screenshot({path:path.join(out,'golden-mobile.png'),fullPage:true})
    }
    assert.deepEqual(errors,[])
    console.log(await page.innerText('#summary'))
  } finally {await browser.close()}
}
check().catch(e=>{console.error(e);process.exitCode=1})
