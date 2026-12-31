// Capture actual skinned GLB poses on the gallery's existing WebGL renderer.
const {spawn}=require('node:child_process')
const {once}=require('node:events')
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')

module.exports=async function showcase(page,root){
  const file=path.join(root,'models.partial.mp4')
  const proc=spawn('ffmpeg',['-y','-hide_banner','-loglevel','error','-framerate','24','-f','image2pipe',
    '-vcodec','mjpeg','-i','pipe:0','-c:v','libx264','-threads','5','-preset','fast','-crf','16',
    '-pix_fmt','yuv420p','-movflags','+faststart','-an',file],{windowsHide:true,stdio:['pipe','inherit','inherit']})
  const closed=once(proc,'close')
  try{
    await page.evaluate(async()=>{
      const canvas=document.createElement('canvas')
      canvas.width=1600;canvas.height=900
      const g=canvas.getContext('2d',{alpha:false}),s=window.studio
      const cast=[]
      for(const [index,h,y] of [[0,2.81,.79],[13,2.62,.99],[3,1.79,.63],
                               [2,2.76,1.01],[1,2.62,.99],[4,6.46,1.66]]){
        await s.load(index)
        const item=window.assets[index]
        cast.push({paint:s.portrait(h,y),name:document.querySelector('#title').textContent,
                   info:item.triangles.toLocaleString()+' 三角面    /    '+item.joints+' 关节引用'})
      }
      function label(v,x,y,size,color,align='left',weight=600){
        g.font=weight+' '+size+'px "Microsoft YaHei UI",sans-serif'
        g.fillStyle=color;g.textAlign=align;g.textBaseline='middle';g.fillText(v,x,y)
      }
      window.film=i=>{
        const chapter=Math.floor(i/192),t=(i%192)/24,attack=t>=5
        const spin=Math.min(t/5,1)
        const yaw=-.44+Math.PI*(1-Math.cos(Math.PI*spin))
        g.fillStyle='#0b1a29';g.fillRect(0,0,1600,900)
        label('Null’s Royale',42,57,36,'#f1f7fb')
        label('模型与骨骼动作',321,59,25,'#99bacd')
        label(attack?'攻击':'行走    /    360°',1434,58,25,'#8eead3','right')
        label('0'+(chapter+1)+' / 02',1556,58,22,'#aac0d2','right')
        for(let j=0;j<3;j++){
          const actor=cast[chapter*3+j],cx=280+j*520
          g.save()
          g.beginPath();g.roundRect(cx-252,108,504,566,26);g.clip()
          const shade=g.createRadialGradient(cx,348,0,cx,371,433)
          shade.addColorStop(0,'#f8fdfc');shade.addColorStop(1,'#b0cbd7')
          g.fillStyle=shade;g.fillRect(cx-252,108,504,566)
          const angle=chapter===1&&j===2?yaw+.2:yaw
          g.drawImage(actor.paint(angle,attack?t-5:t,attack),cx-256,111)
          g.restore()
          label(actor.name,cx,728,29,'#f5f9fb','center')
          label(actor.info,cx,775,21,'#a3c0d3','center',400)
        }
        g.fillStyle='#294354';g.fillRect(38,824,1524,4)
        g.fillStyle='#8eead3';g.fillRect(38,824,1524*(i+1)/384,4)
        label('取自 15.535.13 安装包    /    原始骨骼关键帧    /    独立取景，尺寸不代表战场比例',40,862,19,'#a6bdce','left',400)
        return canvas.toDataURL('image/jpeg',.962).split(',')[1]
      }
    })
    for(let i=0;i<384;i++){
      const bytes=Buffer.from(await page.evaluate(i=>window.film(i),i),'base64')
      if(i===1||i===193)fs.writeFileSync(path.join(root,i===1?'models.jpg':'variants.jpg'),bytes)
      if(!proc.stdin.write(bytes))await once(proc.stdin,'drain')
    }
  }finally{proc.stdin.end()}
  assert.equal((await closed)[0],0)
  fs.renameSync(file,path.join(root,'models.mp4'))
  console.log('PASS model reel, 384 rendered frames')
}
