// 極簡 CDP（Chrome DevTools Protocol）客戶端：只用 Node 24 內建的 fetch 與 WebSocket，不裝任何套件。
// launchEdge 開 headless Edge（--user-data-dir 一定是本工具資料夾旁的 edge_profile，不碰使用者的 Edge）；
// Cdp.connect 連第一個 page 分頁；closeBrowser 先用 CDP 的 Browser.close 關。
import { spawn } from 'node:child_process';

export const sleep = ms => new Promise(r => setTimeout(r, ms));

export async function launchEdge({ exe, profile, port, width = 1280, height = 900, detached = false }) {
  const args = ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-extensions',
    '--disable-sync', '--disable-background-networking', '--disable-component-update', '--disable-features=msEdgeSidebarV2,Translate',
    '--hide-scrollbars', '--force-device-scale-factor=1', '--lang=zh-TW',
    `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, `--window-size=${width},${height}`, 'about:blank'];
  const child = spawn(exe, args, { stdio: 'ignore', detached });
  if (detached) child.unref();
  for (let i = 0; i < 100; i++) {
    await sleep(200);
    try { const v = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json(); if (v.webSocketDebuggerUrl) return { child, version: v }; } catch { /* 還沒起來 */ }
  }
  throw new Error('Edge 的 DevTools 端點沒有起來（port ' + port + '）');
}

export async function closeBrowser(port) {
  try {
    const v = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
    const ws = new WebSocket(v.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    ws.send(JSON.stringify({ id: 1, method: 'Browser.close' }));
    await sleep(800);
    try { ws.close(); } catch { /* 已關 */ }
    return true;
  } catch { return false; }
}

export class Cdp {
  constructor(ws) {
    this.ws = ws; this.id = 0; this.pending = new Map(); this.listeners = new Map();
    ws.onmessage = ev => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) { const { res, rej, t } = this.pending.get(m.id); clearTimeout(t); this.pending.delete(m.id); m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result); }
      else if (m.method) for (const cb of this.listeners.get(m.method) || []) cb(m.params);
    };
  }

  static async connect(port) {
    let page = null;
    for (let i = 0; i < 50 && !page; i++) {
      try { page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page'); } catch { /* 等 */ }
      if (!page) await sleep(200);
    }
    if (!page) throw new Error('找不到 page 分頁');
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    return new Cdp(ws);
  }

  send(method, params = {}, timeoutMs = 120000) {
    return new Promise((res, rej) => {
      const i = ++this.id;
      const t = setTimeout(() => { this.pending.delete(i); rej(new Error(`CDP 逾時：${method}`)); }, timeoutMs);
      this.pending.set(i, { res, rej, t });
      this.ws.send(JSON.stringify({ id: i, method, params }));
    });
  }

  on(method, cb) { if (!this.listeners.has(method)) this.listeners.set(method, []); this.listeners.get(method).push(cb); }

  // 在頁面執行 JS（可 await），回傳值；頁面丟例外時這裡丟 Error（訊息含頁面的例外）
  async eval(expression, timeoutMs = 600000) {
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, timeout: timeoutMs }, timeoutMs + 5000);
    if (r.exceptionDetails) {
      const d = r.exceptionDetails;
      throw new Error('頁面例外：' + ((d.exception && (d.exception.description || d.exception.value)) || d.text));
    }
    return r.result ? r.result.value : undefined;
  }

  async mouse(type, x, y, extra = {}) {
    await this.send('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : (type === 'mousePressed' || extra.dragging) ? 1 : 0, clickCount: 1, ...extra });
  }

  // 真的拖曳：按下 → 分 steps 步移動 → 放開（座標是視窗座標）
  async drag(x0, y0, x1, y1, steps = 16) {
    await this.mouse('mouseMoved', x0, y0);
    await sleep(80);
    await this.mouse('mousePressed', x0, y0);
    for (let i = 1; i <= steps; i++) {
      await this.mouse('mouseMoved', x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps, { dragging: true });
      await sleep(25);
    }
    await this.mouse('mouseReleased', x1, y1);
  }

  async setViewport(width, height) {
    await this.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
  }

  async shot({ clip, format = 'webp', quality = 85 } = {}) {
    const p = { format, captureBeyondViewport: false, fromSurface: true };
    if (format !== 'png') p.quality = quality;
    if (clip) p.clip = { ...clip, scale: 1 };
    const r = await this.send('Page.captureScreenshot', p);
    return Buffer.from(r.data, 'base64');
  }

  close() { try { this.ws.close(); } catch { /* 已關 */ } }
}
