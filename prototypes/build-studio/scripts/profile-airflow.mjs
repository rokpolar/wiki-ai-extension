// Start Vite on 127.0.0.1:5199. Chrome DevTools pipe, isolated profile, no extensions.
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { once } from 'node:events';

const profile = mkdtempSync(join(tmpdir(), 'studio-profile-'));
const chrome = spawn(process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  ['--headless=new', '--no-first-run', '--no-default-browser-check', '--disable-extensions',
   '--disable-background-networking', '--remote-debugging-pipe', '--user-data-dir=' + profile,
   '--enable-unsafe-swiftshader', 'about:blank'], { stdio: ['ignore','ignore','ignore','pipe','pipe'] });
let buffer = '', id = 0, sessionId;
const pending = new Map();
chrome.stdio[4].setEncoding('utf8').on('data', chunk => {
  buffer += chunk;
  const packets = buffer.split('\0');
  buffer = packets.pop();
  for (const packet of packets) {
    const message = JSON.parse(packet);
    if (message.method === 'Runtime.consoleAPICalled') console.log(...message.params.args.map(a => a.value));
    pending.get(message.id)?.(message);
    pending.delete(message.id);
  }
});
function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    pending.set(++id, msg => msg.error ? reject(Error(msg.error.message)) : resolve(msg.result));
    chrome.stdio[3].write(JSON.stringify({ method, params, id, sessionId }) + '\0');
  });
}
async function measure(count, baseline) {
  const { StudioEngine } = await import(baseline ? '/src/engine/ProfileOldEngine.ts' : '/src/engine/StudioEngine.ts');
  document.body.innerHTML = '<div style="width:1280px;height:720px"></div>';
  const e = new StudioEngine(document.body.firstChild, { caseId:'lp-p8', caseOpacity:0.36, viewMode:'airflow' });
  e.setAirflowConfig({top:'exhaust', rear:'exhaust', showParticles:true, showArrows:true, fanRpm:1200});
  await e.loadCaseById('lp-p8');
  await Promise.all([...e.glbLoadingPromises.values()]);
  await new Promise(r => setTimeout(r, 500));
  const r = e.renderer, gl = r.getContext();
  const ext = gl.getExtension('WEBGL_debug_renderer_info');
  console.log(navigator.userAgent, ext && gl.getParameter(ext.UNMASKED_RENDERER_WEBGL),
    gl.drawingBufferWidth, gl.drawingBufferHeight, gl.getParameter(gl.SAMPLES), gl.getParameter(gl.DEPTH_BITS),
    JSON.stringify(e.getSceneMetrics()));
  const raf = () => new Promise(resolve => requestAnimationFrame(resolve));
  for (const rotate of [false, true]) {
    const before = await raf();
    let now = before, n = 0;
    const original = r.render;
    r.render = function (...args) {
      if (args[0] === e.scene && !e.airflowCache || args[0] === e.airflowParticleSystem.group) n++;
      return original.apply(this, args);
    };
    while (now - before < 1500) {
      if (rotate) {
        e.camera.position.sub(e.controls.target).applyAxisAngle(e.camera.up, 0.01).add(e.controls.target);
        e.controls.update();
      }
      now = await raf();
    }
    r.render = original;
    console.log(rotate?'orbit':'idle', 'RAF fps', n*1000/(now-before));
  }
  e.setCameraAngle('hero',false);
  r.info.autoReset = false;
  let clock = performance.now();
  const pixel = new Uint8Array(4);
  function frame(move) {
    if (move) {
      e.camera.position.sub(e.controls.target).applyAxisAngle(e.camera.up, 0.017).add(e.controls.target);
      e.controls.update();
    }
    cancelAnimationFrame(e.rafId);
    r.info.reset();
    e.tick(clock += 40);
    cancelAnimationFrame(e.rafId);
    gl.readPixels(0,0,1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel);
    if (gl.getError()) throw Error('WebGL error');
  }
  for (const move of [false,true]) {
    for (let i=0;i<4;i++) frame(move);
    const times = [];
    for (let i=0;i<count;i++) {
      const t = performance.now();
      frame(move);
      times.push(performance.now()-t);
    }
    const mean = times.reduce((a,b)=>a+b)/count;
    console.log(move?'orbit':'idle',JSON.stringify(r.info.render),'mean',mean,'p95',
      times.sort((a,b)=>a-b)[Math.ceil(count*0.95)-1], 'fps',1000/mean);
  }
  if (e.airflowCache) {
    const group = e.airflowParticleSystem.group;
    const pixels = () => {
      const image = new Uint8Array(gl.drawingBufferWidth * gl.drawingBufferHeight * 4);
      gl.readPixels(0,0,gl.drawingBufferWidth,gl.drawingBufferHeight,gl.RGBA,gl.UNSIGNED_BYTE,image);
      return image;
    };
    function compare(name,a,b) {
      let changed=0, max=0, sum=0;
      for(let i=0;i<a.length;i+=4) {
        let delta=0;
        for(let j=0;j<4;j++) delta=Math.max(delta,Math.abs(a[i+j]-b[i+j]));
        if(delta) changed++;
        sum+=delta;
        max=Math.max(delta,max);
      }
      console.log(name,changed,max,sum);
    }
    const direct = () => { r.render(e.scene,e.camera); return pixels(); };
    const cached = () => { e.airflowCache.render(r,e.scene,e.camera,e.airflowParticleSystem,e.mateMarkerRoot); return pixels(); };
    e.airflowCache.invalidate();
    const live = direct(), bake = cached();
    compare('live vs bake',live,bake);
    compare('bake vs replay',bake,cached());
    group.visible=false;
    const background=direct();
    group.visible=true;
    compare('visible streamlines',background,live);
    const mesh=group.children[0];
    mesh.visible=false;
    compare('static vs cache',background,cached());
    mesh.visible=true;
    mesh.material.depthTest=false;
    compare('occluded',live,direct());
    mesh.material.depthTest=true;
    console.log('error',gl.getError(), 'double sided', e.materialRegistry.filter(x=>x.material.side===2).length);
  }
  e.dispose();
}
try {
  const { targetId } = await send('Target.createTarget', { url:'about:blank' });
  ({ sessionId } = await send('Target.attachToTarget', { targetId, flatten:true }));
  await send('Runtime.enable');
  await send('Page.navigate', { url:'http://127.0.0.1:5199/src/vite-env.d.ts' });
  await new Promise(r => setTimeout(r, 500));
  const res = await send('Runtime.evaluate', { expression:'('+measure+')('+Number(process.argv[2] || 40)+','+Boolean(process.argv[3])+')', awaitPromise:true });
  if (res.exceptionDetails) throw Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text);
} finally {
  chrome.kill();
  await once(chrome,'exit');
  rmSync(profile,{recursive:true,force:true});
}
