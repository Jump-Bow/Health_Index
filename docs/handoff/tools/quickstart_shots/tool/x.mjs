// 探索用的小指令（開發這套工具時一步一步看畫面用；正式重跑用 shoot.mjs）：
//   node x.mjs launch            開一個背景 headless Edge（port 9341、profile＝工作資料夾 QS_WORK 底下的 edge_profile）
//   node x.mjs nav <url>
//   node x.mjs eval <js 檔或 -e 'expr'>   （會先注入 page_helpers.js）
//   node x.mjs shot <out.png> [高度]
//   node x.mjs close             Browser.close（之後再用 stop.ps1 edge 清殘留）
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { launchEdge, closeBrowser, Cdp, sleep } from './cdp.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const GUIDE = dirname(HERE);
const PORT = 9341;
const EXE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const [cmd, a1, a2] = process.argv.slice(2);

if (cmd === 'launch') {
  const { version } = await launchEdge({ exe: EXE, profile: join(process.env.QS_WORK || join(tmpdir(), 'quickstart_shots_work'), 'edge_profile'), port: PORT, detached: true });
  console.log('edge up', version.Browser);
  process.exit(0);
}
if (cmd === 'close') { console.log('closed', await closeBrowser(PORT)); process.exit(0); }

const c = await Cdp.connect(PORT);
await c.send('Page.enable');
await c.send('Runtime.enable');
if (cmd === 'nav') {
  await c.setViewport(1280, 900);
  await c.send('Page.navigate', { url: a1 });
  await sleep(2500);
  console.log(await c.eval('document.title'));
} else if (cmd === 'eval') {
  await c.eval(readFileSync(join(HERE, 'page_helpers.js'), 'utf8'));
  const src = a1 === '-e' ? a2 : readFileSync(a1, 'utf8');
  const v = await c.eval(`(async () => { ${src.includes('return') ? src : 'return (' + src + ')'} })()`);
  console.log(typeof v === 'string' ? v : JSON.stringify(v, null, 1));
} else if (cmd === 'drag') {
  const [x0, y0, x1, y1] = process.argv.slice(3).map(Number);
  await c.drag(x0, y0, x1, y1);
  await sleep(1500);
  console.log('dragged');
} else if (cmd === 'clip') {
  const [y, h] = [Number(a2), Number(process.argv[5] || 900)];
  const r = await c.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true, clip: { x: 0, y, width: 1280, height: h, scale: 1 } });
  writeFileSync(a1, Buffer.from(r.data, 'base64'));
  console.log('saved', a1);
} else if (cmd === 'shot') {
  const h = Number(a2 || 900);
  await c.setViewport(1280, h);
  await sleep(300);
  writeFileSync(a1, await c.shot({ format: 'png' }));
  await c.setViewport(1280, 900);
  console.log('saved', a1);
}
c.close();
process.exit(0);
