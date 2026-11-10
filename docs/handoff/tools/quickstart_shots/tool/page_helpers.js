// 注入到頁面的小工具（window.H）。只讀寫畫面，不呼叫任何外部網址。
(() => {
  if (window.H && window.H.__v === 4) return 'H already';
  const H = { __v: 4 };
  H.g = id => document.getElementById(id);
  H.sleep = ms => new Promise(r => setTimeout(r, ms));
  H.text = id => { const e = typeof id === 'string' ? document.getElementById(id) : id; return e ? e.innerText : null; };
  H.vis = el => { if (!el) return false; const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  // 原生 input 設值（React 認得的寫法），再送 input/change/blur
  H.setInput = (id, val) => {
    const el = typeof id === 'string' ? document.getElementById(id) : id;
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, val);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    el.dispatchEvent(new Event('blur', { bubbles: true }));
  };
  // Dash 元件的 props（下拉、勾選、RadioItems、DataTable）
  H.set = (id, props) => dash_clientside.set_props(id, props);
  H.setv = (id, value) => dash_clientside.set_props(id, { value });
  H.props = (id, prop) => {
    const s = window.store && window.store.getState(); if (!s) return null;
    const p = s.paths.strs[id]; if (!p) return null;
    const c = p.reduce((o, k) => (o == null ? o : o[k]), s.layout);
    return c && c.props ? c.props[prop] : null;
  };
  H.click = id => { const e = typeof id === 'string' ? document.getElementById(id) : id; if (!e) throw new Error('找不到 ' + id); e.click(); return true; };
  H.busy = () => {
    const b = document.getElementById('ui-busy-message');
    return (document.title || '').startsWith('Updating') || !!(b && b.innerText.trim()) ||
      [...document.querySelectorAll('._dash-loading, ._dash-loading-callback, .dash-spinner, [data-dash-is-loading="true"]')].some(H.vis);
  };
  // 等到連續 q 毫秒都不忙（Dash 標題不是 Updating…、頁首沒有「正在…」、沒有轉圈）；回秒數或 'timeout'
  H.idle = async (ms = 180000, q = 900) => {
    const t0 = performance.now(); let last = performance.now();
    while (performance.now() - t0 < ms) {
      if (H.busy()) last = performance.now();
      if (performance.now() - last > q) return +((performance.now() - t0) / 1000).toFixed(2);
      await H.sleep(50);
    }
    return 'timeout';
  };
  H.until = async (fn, ms = 180000, step = 120) => {
    const t0 = performance.now();
    while (performance.now() - t0 < ms) {
      try { if (fn()) return +((performance.now() - t0) / 1000).toFixed(2); } catch (e) { /* 還沒出現 */ }
      await H.sleep(step);
    }
    return 'timeout';
  };
  H.has = (id, s) => (H.text(id) || '').includes(s);
  H.go = async label => {
    const b = [...document.querySelectorAll('.pg-nav-item')].find(x => x.innerText.includes(label));
    if (!b) throw new Error('找不到左側選單：' + label);
    b.click(); await H.sleep(700); return await H.idle(60000, 600);
  };
  // 依「標籤字」點 RadioItems／Checklist 的選項
  H.pick = (containerId, labelText) => {
    const box = document.getElementById(containerId);
    const lab = [...box.querySelectorAll('label')].find(l => l.innerText.includes(labelText));
    if (!lab) throw new Error(containerId + ' 沒有選項：' + labelText);
    const inp = lab.querySelector('input') || (lab.htmlFor && document.getElementById(lab.htmlFor));
    (inp || lab).click(); return lab.innerText.trim();
  };
  H.buttonByText = (text, within) => {
    const root = within ? (typeof within === 'string' ? document.getElementById(within) : within) : document;
    return [...root.querySelectorAll('button')].find(b => H.vis(b) && b.innerText.trim().includes(text)) || null;
  };
  H.rect = el => { const e = typeof el === 'string' ? document.getElementById(el) : el; if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.x, y: r.y + scrollY, w: r.width, h: r.height, vy: r.y }; };

  // ---- 找元件（註記用）：{id} ｜ {selector} ｜ {text, tag?, within?, nth?}（找「自己的字含 text」的最小可見元件）----
  H.find = t => {
    if (t.id) { const e = document.getElementById(t.id); return e && H.vis(e) ? e : (e ? H.visibleChild(e) : null); }
    const root = t.within ? document.getElementById(t.within) : document.body;
    if (!root) return null;
    if (t.selector) { const all = [...root.querySelectorAll(t.selector)].filter(H.vis); return all[t.nth || 0] || null; }
    const tags = t.tag ? t.tag : 'button,label,summary,h1,h2,h3,h4,h5,p,span,strong,small,td,th,li,a,div';
    const cands = [...root.querySelectorAll(tags)].filter(e => H.vis(e) && e.innerText && e.innerText.includes(t.text));
    // 只留最內層（自己的子元件都不含這段字）
    const inner = cands.filter(e => !cands.some(o => o !== e && e.contains(o)));
    inner.sort((a, b) => { const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect(); return (ra.top - rb.top) || (ra.left - rb.left); });
    return inner[t.nth || 0] || null;
  };
  H.visibleChild = e => [...e.querySelectorAll('*')].find(H.vis) || null;

  // ---- 註記浮層：紅框＋編號圈（文件座標，截完 H.unannotate() 移除）----
  H.annotate = marks => {
    H.unannotate();
    const layer = document.createElement('div');
    layer.id = '__guide_marks';
    layer.style.cssText = 'position:absolute;left:0;top:0;width:0;height:0;z-index:2147483646;pointer-events:none;';
    document.body.appendChild(layer);
    const out = [];
    // 先量好每一個紅框，編號圈才能避開別人的框
    const items = marks.map(m => {
      const el = H.find(m);
      if (!el) return { m, el: null };
      const r = el.getBoundingClientRect();
      const pad = m.pad != null ? m.pad : 3;
      return { m, el, x: r.left + scrollX - pad, y: r.top + scrollY - pad, w: r.width + 2 * pad, h: r.height + 2 * pad };
    });
    const boxes = items.filter(i => i.el && i.m.kind !== 'circle');
    const placed = [];
    const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
    const sbEl = document.querySelector('.pg-sidebar');
    const minX = (sbEl ? sbEl.getBoundingClientRect().right : 0) + scrollX + 4;
    for (const it of items) {
      const m = it.m;
      if (!it.el) { out.push({ ...m, found: false }); continue; }
      const { x, y, w, h } = it;
      const color = m.color || '#e11d2e';
      if (m.kind !== 'circle') {
        const box = document.createElement('div');
        box.style.cssText = `position:absolute;left:${x}px;top:${y}px;width:${w}px;height:${h}px;border:3px solid ${color};border-radius:6px;box-sizing:border-box;box-shadow:0 0 0 2px rgba(255,255,255,.85);`;
        layer.appendChild(box);
      }
      if (m.n != null) {
        const c = document.createElement('div');
        const d = 26;
        // 候選位置：紅框左邊（對齊上緣附近）→ 左上角 → 框的上方靠左 → 框的右邊；取第一個不壓到別的紅框與編號、也不壓到側欄的
        // pos（選用）：'left'｜'tl'｜'above'｜'right'｜'below' 先試這個位置（例如輸入格上面有標籤字時用 'right'，免得編號圈蓋到標籤）
        const at = { left: [x - d - 5, y + Math.min(h / 2, 20) - d / 2], tl: [x - d / 2 - 2, y - d / 2 - 2], above: [x, y - d - 4],
          right: [x + w + 5, y + Math.min(h / 2, 20) - d / 2], below: [x + w / 2 - d / 2, y + h + 4] };
        let order = ['left', 'tl', 'above', 'right'];
        if (m.pos && at[m.pos]) order = [m.pos, ...order.filter(k => k !== m.pos)];
        const cands = order.map(k => at[k]).map(([cx, cy]) => ({ x: cx, y: Math.max(cy, scrollY + 2), w: d, h: d }));
        const ok = cands.filter(p => p.x >= minX);
        const free = ok.find(p => !boxes.some(b => b !== it && hit(p, b)) && !placed.some(q => hit(p, q)));
        const pos = free || ok[0] || cands[1];
        placed.push(pos);
        const cx = pos.x, cy = pos.y;
        c.textContent = String(m.n);
        c.style.cssText = `position:absolute;left:${cx}px;top:${cy}px;width:${d}px;height:${d}px;border-radius:50%;background:${color};color:#fff;font:700 15px/26px system-ui,sans-serif;text-align:center;box-shadow:0 0 0 2px #fff;`;
        layer.appendChild(c);
      }
      if (m.note) {
        const n = document.createElement('div');
        n.textContent = m.note;
        n.style.cssText = `position:absolute;left:0;top:0;white-space:nowrap;background:${color};color:#fff;font:600 13px/1.4 system-ui,sans-serif;padding:3px 8px;border-radius:4px;box-shadow:0 0 0 2px #fff;`;
        layer.appendChild(n);
        // 右邊放得下就放右邊；否則放在紅框上緣、靠右（框太靠上時放進框內右上角）
        const nw = n.offsetWidth, nh = n.offsetHeight, docW = document.documentElement.clientWidth + scrollX;
        let nx = x + w + 6, ny = y;
        if (nx + nw > docW - 4) { nx = x + w - nw; ny = y - nh - 4; if (ny < scrollY + 2) ny = y + 6; nx = Math.max(nx, x + 6); }
        n.style.left = nx + 'px'; n.style.top = ny + 'px';
      }
      out.push({ ...m, found: true, rect: { x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) } });
    }
    return out;
  };
  H.unannotate = () => { const l = document.getElementById('__guide_marks'); if (l) l.remove(); return true; };
  // 截圖前把 plotly 圖上殘留的滑過提示框拿掉（拖曳框選後，起點那一點的提示框會一直留在圖上）
  H.unhoverAll = () => {
    let n = 0;
    for (const g of document.querySelectorAll('.js-plotly-plot')) { try { window.Plotly.Fx.unhover(g); n += 1; } catch (e) { /* 沒有 Plotly */ } }
    for (const l of document.querySelectorAll('.js-plotly-plot .hoverlayer')) { while (l.firstChild) l.removeChild(l.firstChild); }
    return n;
  };

  // ---- 路徑遮蔽：把真實的暫存路徑換成示意路徑（文字節點、input 的值），截完 H.unmask() 還原 ----
  H.mask = pairs => {
    H.unmask();
    const done = [];
    const swap = s => { let out = s; for (const [from, to] of pairs) { const re = new RegExp(from.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi'); out = out.replace(re, to); } return out; };
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n; while ((n = walker.nextNode())) { const v = n.nodeValue; const w = swap(v); if (w !== v) { done.push({ node: n, v }); n.nodeValue = w; } }
    for (const el of document.querySelectorAll('input, textarea')) {
      const v = el.value; if (!v) continue; const w = swap(v);
      if (w !== v) { done.push({ input: el, v }); el.value = w; }   // 只改畫面上的字，不送事件（不讓 Dash 收到）
    }
    H._masked = done;
    return done.length;
  };
  H.unmask = () => {
    for (const d of H._masked || []) { if (d.node) d.node.nodeValue = d.v; else if (d.input) d.input.value = d.v; }
    H._masked = [];
    return true;
  };
  // 截圖前的隱私檢查：畫面上的字（含 input 的值、下拉顯示的字、圖上的字）不得含這些字
  H.privacy = tokens => {
    const parts = [document.title, document.body.innerText,
      ...[...document.querySelectorAll('input, textarea')].map(e => e.value || ''),
      ...[...document.querySelectorAll('svg text')].map(e => e.textContent || '')];
    const all = parts.join('\n');
    const hits = [];
    for (const t of tokens) {
      const i = all.toLowerCase().indexOf(t.toLowerCase());
      if (i >= 0) hits.push({ token: t, at: all.slice(Math.max(0, i - 60), i + 60) });
    }
    return hits;
  };
  // 畫面上有沒有「載入中」的樣子（截圖前檢查）
  H.loadingNow = () => {
    const words = ['正在載入', '計算中…', 'Loading', '載入中'];
    const vis = [...document.querySelectorAll('._dash-loading, .dash-spinner, ._dash-loading-callback')].filter(H.vis).length;
    const b = document.getElementById('ui-busy-message');
    return { title: document.title, busyText: b ? b.innerText.trim() : '', spinners: vis };
  };
  window.H = H;
  return 'H ok';
})();
// plotly 圖上的日期 → 視窗座標（拖曳框選用）。axis＝'xaxis'、yaxis＝'yaxis'（第一格）
window.H.plotXY = (graphId, xDate, axis = 'xaxis', yaxis = 'yaxis', yFrac = 0.5) => {
  const gd = document.querySelector('#' + graphId + ' .js-plotly-plot') || document.getElementById(graphId);
  const fl = gd._fullLayout, ax = fl[axis], ay = fl[yaxis];
  const r = gd.getBoundingClientRect();
  const x = r.left + ax._offset + ax.l2p(ax.d2l(xDate));
  const y = r.top + ay._offset + ay._length * yFrac;
  return { x: Math.round(x), y: Math.round(y), left: r.left + ax._offset, right: r.left + ax._offset + ax._length };
};
// manifest 的「畫面上看得到的關鍵句子」：元件的字（輸入格取值；有勾選／點選的選項另寫「選中：…」）
window.H.keyText = e => {
  if (!e) return '（找不到）';
  if (e.matches('input, textarea')) return '（輸入格的值）' + (e.value || '');
  let t = (e.innerText || '').replace(/\n{2,}/g, '\n').trim();
  const picked = [...e.querySelectorAll('input:checked')].map(i => ((i.closest('label') || i.parentElement).innerText || '').trim()).filter(Boolean);
  if (picked.length && picked.length <= 8) t = '（選中：' + picked.join('、') + '）\n' + t;
  return t || '（空白）';
};
