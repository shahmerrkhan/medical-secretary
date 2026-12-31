// node render.mjs out.mp4            full render at 30 fps
// node render.mjs --stills dir t..   PNG stills at the given seconds
import {spawn} from 'node:child_process';
import {mkdtempSync, writeFileSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
const here = path.dirname(new URL(import.meta.url).pathname);
const profile = mkdtempSync(path.join(tmpdir(), 'demo-chrome-'));
const chrome = spawn('google-chrome', ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
  '--hide-scrollbars', '--window-size=1920,1080', '--force-device-scale-factor=1', 'about:blank']);
const port = await new Promise(res => chrome.stderr.on('data', d => { const m = /127\.0\.0\.1:(\d+)/.exec(d); if (m) res(m[1]); }));
const page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page');
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r => ws.onopen = r);
let id = 0; const wait = new Map();
ws.onmessage = e => { const m = JSON.parse(e.data); if (wait.has(m.id)) { wait.get(m.id)(m); wait.delete(m.id); } };
const send = (method, params = {}) => new Promise(r => { wait.set(++id, r); ws.send(JSON.stringify({id, method, params})); });
const js = async expression => (await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true})).result.result.value;
await send('Emulation.setDeviceMetricsOverride', {width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false});
await send('Page.navigate', {url: 'file://' + path.join(here, 'index.html')});
while (!(await js('document.readyState==="complete" && typeof seek==="function"'))) await new Promise(r => setTimeout(r, 100));
await js('document.fonts.ready.then(()=>1)');
const dur = await js('DUR');
const shot = async (t, format) => { await js(`seek(${t})`); return Buffer.from((await send('Page.captureScreenshot', {format, ...(format === 'jpeg' && {quality: 95})})).result.data, 'base64'); };
const args = process.argv.slice(2);
if (args[0] === '--stills') {
  for (const t of args.slice(2)) {
    writeFileSync(path.join(args[1], `t${t}.png`), await shot(+t, 'png'));
    const bad = await js(`[...document.querySelectorAll('.s')].filter(s=>+s.style.opacity>0).flatMap(s=>[...s.querySelectorAll('*')].filter(e=>{const r=e.getBoundingClientRect();return r.right>1920||r.bottom>1072||r.left<0||e.scrollWidth>e.clientWidth+1&&e.clientWidth>0}).map(e=>e.textContent.slice(0,40)))`);
    console.log(t, 'dur', dur, bad.length ? 'OVERFLOW ' + JSON.stringify(bad) : 'fits');
  }
} else {
  const ff = spawn('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', '30', '-i', '-',
    '-c:v', 'libx264', '-preset', 'slow', '-crf', '18', '-pix_fmt', 'yuv420p', '-r', '30', '-movflags', '+faststart', args[0]], {stdio: ['pipe', 'inherit', 'inherit']});
  for (let f = 0; f < Math.round(dur * 30); f++) {
    if (!ff.stdin.write(await shot(f / 30, 'jpeg'))) await new Promise(r => ff.stdin.once('drain', r));
  }
  ff.stdin.end();
  await new Promise(r => ff.on('close', r));
  console.log('done', dur);
}
ws.close(); chrome.kill();
await new Promise(r => chrome.on('close', r));
rmSync(profile, {recursive: true, force: true});
