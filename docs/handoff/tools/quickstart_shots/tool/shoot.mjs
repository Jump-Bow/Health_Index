// 圖文手順截圖：開 headless Edge，從資料管理匯入一路走到驗證頁保存，每一步等畫面算完再截圖（WebP、寬 1280）。
// 用法（伺服器要先起來，見 ..\run_all.sh；run_all.sh 會帶 --work）：
//   node shoot.mjs --work 工作資料夾 [--base http://127.0.0.1:8921] [--out 工作資料夾\shots] [--marks ..\annotations.json | --no-marks] [--quality 85] [--max-kb 150]
// 產出：out\NN_名稱.webp（原樣）、out\NN_名稱.marked.webp（有指定註記時另存一張）、out\manifest.json。
// 工作資料夾（練習資料 rt、sim，Edge 的 edge_profile，截圖 shots）＝--work，沒給時用環境變數 QS_WORK，再沒有就是系統暫存資料夾底下的 quickstart_shots_work。
// 不安裝套件、不下載；只連 127.0.0.1。
import { readFileSync, writeFileSync, mkdirSync, rmSync, existsSync, readdirSync, unlinkSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { tmpdir, userInfo, homedir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { launchEdge, closeBrowser, Cdp, sleep } from './cdp.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const GUIDE = dirname(HERE);   // 這個工具的資料夾（annotations.json、stop.ps1）
const args = process.argv.slice(2);
const opt = (name, dflt) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : dflt; };
const BASE = opt('--base', 'http://127.0.0.1:8921');
const WORK = resolve(opt('--work', process.env.QS_WORK || join(tmpdir(), 'quickstart_shots_work')));
const OUT = resolve(opt('--out', join(WORK, 'shots')));
const MARKS_FILE = args.includes('--no-marks') ? null : resolve(opt('--marks', join(GUIDE, 'annotations.json')));
const QUALITY = Number(opt('--quality', 85));
const MAX_BYTES = Number(opt('--max-kb', 150)) * 1024;
const CDP_PORT = Number(opt('--cdp-port', 9341));
const EXE = opt('--edge', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe');
const PROFILE = join(WORK, 'edge_profile');
const RT = join(WORK, 'rt');
const WIN = p => p.replace(/\//g, '\\');
const PI1 = WIN(join(RT, 'pi', 'L1_2025-02', 'converted'));
const PI2 = WIN(join(RT, 'pi', 'L1_2025-06', 'converted'));
const UNITS_CSV = join(WORK, 'sim', 'lab_sim', 'units_L1.csv');
const USER = 'A01';
const WIDTH = 1280, BASE_H = 900, FOOTER_H = 92;
// 畫面上的暫存路徑 → 示意路徑（照指南的 D:\HI_trial\pi 版面）；之後再做隱私檢查
const MASK = [[WIN(RT), 'D:\\HI_trial'], [RT.replace(/\\/g, '/'), 'D:/HI_trial'], [WIN(WORK), 'D:\\HI_trial\\work']];
// 隱私檢查：畫面上不得出現這台電腦的使用者名稱、家目錄、暫存資料夾、工作資料夾、repo 的路徑與 repo 路徑裡的非英數資料夾名，
// 也不得出現一般的使用者資料夾寫法；另可用環境變數 QS_PRIVACY_EXTRA 加字（逗號分隔）。找到就不存那張圖。
const REPO_PATH = process.env.QS_REPO || resolve(GUIDE, '..', '..', '..', '..');
const PRIVACY = [...new Set([userInfo().username, homedir(), tmpdir(), WORK, REPO_PATH,
  ...REPO_PATH.split(/[\\/]/).filter(x => /[^\x00-\x7f]/.test(x)),
  ['App', 'Data'].join(''), 'C:\\Users', 'C:/Users', ...(process.env.QS_PRIVACY_EXTRA || '').split(',')]
  .flatMap(t => [String(t || ''), String(t || '').replace(/\\/g, '/')]).filter(t => t.length >= 3 || /[^\x00-\x7f]/.test(t)))];

const marksCfg = MARKS_FILE && existsSync(MARKS_FILE) ? JSON.parse(readFileSync(MARKS_FILE, 'utf8')) : {};
const helpers = readFileSync(join(HERE, 'page_helpers.js'), 'utf8');
const t0run = Date.now();
const manifest = { generated_at: new Date().toISOString(), base: BASE, quality: QUALITY, width: WIDTH, max_kb: MAX_BYTES / 1024,
  marks_file: MARKS_FILE && existsSync(MARKS_FILE) ? MARKS_FILE.replace(GUIDE, '<tool>') : null,
  mask_note: '畫面上的暫存路徑（含使用者名稱）在截圖前換成示意路徑 D:\\HI_trial\\…（只改畫面上的字，不送給伺服器）；有換的那幾張 masked > 0。',
  shots: [], errors: [] };
let c = null;
let pending = [];   // 上一張圖之後做了哪些動作（寫進 manifest）
let seq = 0;

const log = (...a) => console.log(`[${((Date.now() - t0run) / 1000).toFixed(1)}s]`, ...a);
async function inject() { await c.eval(helpers); }
async function ev(src) { return await c.eval(`(async () => { ${src} })()`); }
async function act(desc, src) {
  const t = Date.now();
  const r = await ev(src);
  const sec = +((Date.now() - t) / 1000).toFixed(1);
  if (r && r.timeout) throw new Error(`等不到畫面：${desc}（${JSON.stringify(r).slice(0, 300)}）`);
  pending.push({ do: desc, sec, ...(r && r.note ? { note: r.note } : {}) });
  log('  ·', desc, sec + 's');
  return r;
}
// until 的結果是 'timeout' 時丟錯（fail loud）
const W = (cond, ms = 180000) => `{ const __w = await H.until(() => (${cond}), ${ms}); if (__w === 'timeout') return { timeout: true, cond: ${JSON.stringify(cond)} }; }`;
const IDLE = (q = 1000) => `await H.sleep(300); await H.idle(120000, ${q});`;

async function mouseAway() { await c.mouse('mouseMoved', 100, 580); await sleep(250); }
// 真的滑鼠點一下（視窗座標）
async function clickAt(x, y) { await c.mouse('mouseMoved', x, y); await sleep(150); await c.mouse('mousePressed', x, y); await sleep(60); await c.mouse('mouseReleased', x, y); await sleep(300); }
// 圖右上角工具列的按鈕（plotly 的 data-title）：先把滑鼠停在圖上讓工具列出現，再真的點那顆鈕
async function modebar(graphId, title) {
  const g = await ev(`const q = document.getElementById('${graphId}').getBoundingClientRect(); return { x: q.left + 60, y: q.top + 10 };`);
  await c.mouse('mouseMoved', g.x, g.y); await sleep(500);
  const b = await ev(`const b = document.querySelector('#${graphId} .modebar-btn[data-title="${title}"]'); if (!b) return null; const r = b.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 };`);
  if (!b) throw new Error(`找不到圖上的工具列按鈕：${title}`);
  await clickAt(b.x, b.y);
  return b;
}
// 加拍的圖（手順要用、但不是主流程）：出錯時寫進 errors、不中斷主流程
async function extra(name, fn) {
  try { await fn(); } catch (e) { manifest.errors.push(`加拍 ${name} 失敗：${e && e.message || e}`); log('   extra failed', name, e && e.message); pending = []; await mouseAway(); }
}

// 截一張：region＝{top, bottom}（元件 id 字串或 H.find 的條件）、padTop/padBottom、maxH；footer＝精靈頁尾（黏在畫面底）留位置
async function shot(name, spec) {
  seq += 1;
  const id = `${String(seq).padStart(2, '0')}_${name}`;
  log('shot', id);
  await mouseAway();
  const idle = await ev(`return await H.idle(60000, 800);`);
  await ev(`if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur(); return 1;`);
  const masked = await ev(`return H.mask(${JSON.stringify(MASK)});`);
  await sleep(150);
  const reg = await ev(`
    const pick = t => typeof t === 'string' ? document.getElementById(t) : H.find(t);
    const a = pick(${JSON.stringify(spec.top)}), b = pick(${JSON.stringify(spec.bottom || spec.top)});
    if (!a || !b) return { err: true, a: !!a, b: !!b };
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return { top: Math.max(0, Math.round(ra.top + scrollY - ${spec.padTop ?? 12})), bottom: Math.round(rb.bottom + scrollY + ${spec.padBottom ?? 16}) };`);
  if (reg.err) throw new Error(`找不到截圖範圍的元件：${id} ${JSON.stringify(reg)}`);
  const h = Math.min(Math.max(reg.bottom - reg.top, spec.minH || 360), spec.maxH || 1400);
  const vh = h + (spec.footer ? FOOTER_H : 0);
  await c.setViewport(WIDTH, vh);
  await sleep(450);
  // 換了視窗高度後版面可能移動：捲動後再量一次頂端元件，用「當下」的位置算 clip（CDP 的 clip 是文件座標）
  const live = await ev(`
    const pick = t => typeof t === 'string' ? document.getElementById(t) : H.find(t);
    const a = pick(${JSON.stringify(spec.top)});
    let want = Math.max(0, Math.round(a.getBoundingClientRect().top + scrollY - ${spec.padTop ?? 12}));
    for (let i = 0; i < 3; i++) {
      window.scrollTo(0, want); await H.sleep(250);
      const now = Math.max(0, Math.round(a.getBoundingClientRect().top + scrollY - ${spec.padTop ?? 12}));
      if (Math.abs(now - want) <= 1) break;
      want = now;
    }
    const off = Math.max(0, Math.round(a.getBoundingClientRect().top - ${spec.padTop ?? 12}));
    return { y: scrollY, off, want };`);
  const clip = { x: 0, y: live.y + live.off, width: WIDTH, height: vh - live.off };
  if (Math.abs(live.want - reg.top) > 2) log('   (版面移動', reg.top, '→', live.want, ')');
  await ev(`return H.unhoverAll();`);   // 2026-11-11：拿掉 plotly 圖上殘留的滑過提示框（例如驗證頁 ④ 拖曳起點那一點）
  if (spec.hover) {                      // 要讓圖右上角的工具列出現時：滑鼠停在圖上（spec.hover＝回傳視窗座標 {x, y} 的 JS）
    const p = await ev(spec.hover);
    await c.mouse('mouseMoved', p.x, p.y); await sleep(700);
  }
  if (spec.before) await ev(spec.before);
  const privacy = await ev(`return H.privacy(${JSON.stringify(PRIVACY)});`);
  const loading = await ev(`return H.loadingNow();`);
  const keys = await ev(`
    const pick = t => typeof t === 'string' ? document.getElementById(t) : H.find(t);
    return ${JSON.stringify(spec.keys || [])}.map(k => ({ from: typeof k === 'string' ? k : (k.id || k.text || k.selector),
      text: H.keyText(pick(k)).slice(0, ${spec.keyMax || 700}) }));`);
  const maskedIn = await ev(`return (H._masked || []).map(d => { const el = d.node ? d.node.parentElement : d.input; if (!el || !H.vis(el)) return null; const r = el.getBoundingClientRect(); const top = r.top + scrollY; return (top < ${clip.y + clip.height} && top + r.height > ${clip.y}) ? (d.node ? d.node.nodeValue : d.input.value).slice(0, 160) : null; }).filter(Boolean);`);
  // 2026-11-18（F2）：記下範圍本身有多高、有沒有被 maxH 截掉（重拍後核對用；有意只截開頭的圖例外）
  const entry = { file: null, core: spec.core !== false, step: spec.step, title: spec.title, actions: pending, region: { top: clip.y, height: clip.height },
    want_height: reg.bottom - reg.top, cut_by_maxH: reg.bottom - reg.top > (spec.maxH || 1400), masked_on_page: masked, masked_in_shot: maskedIn,
    privacy_hits: privacy, idle_wait_sec: idle, loading_at_capture: loading, key_text: keys };
  pending = [];
  if (privacy.length) {
    entry.blocked = '隱私檢查沒過：畫面上還有不該出現的字，這張不存檔';
    manifest.shots.push(entry); manifest.errors.push(`${id}: privacy ${JSON.stringify(privacy).slice(0, 300)}`);
    await ev('H.unmask();'); await c.setViewport(WIDTH, BASE_H);
    return;
  }
  if (loading.busyText || loading.spinners || loading.title.startsWith('Updating')) manifest.errors.push(`${id}: 截圖當下還在算 ${JSON.stringify(loading)}`);
  // 原樣
  let q = QUALITY, buf = await c.shot({ clip, quality: q });
  while (buf.length > MAX_BYTES && q > 70) { q -= 5; buf = await c.shot({ clip, quality: q }); }
  const post = await ev(`return H.privacy(${JSON.stringify(PRIVACY)});`);
  if (post.length) { entry.blocked = '截圖後的隱私檢查沒過（畫面在截圖時被重畫？），這張不存檔'; entry.privacy_hits = post; manifest.shots.push(entry); manifest.errors.push(`${id}: privacy(after) ${JSON.stringify(post).slice(0, 300)}`); await ev('H.unmask();'); await c.setViewport(WIDTH, BASE_H); return; }
  const file = `${id}.webp`;
  writeFileSync(join(OUT, file), buf);
  Object.assign(entry, { file, bytes: buf.length, kb: +(buf.length / 1024).toFixed(1), quality: q, width: WIDTH, height: clip.height, over_budget: buf.length > MAX_BYTES });
  // 註記（有指定才做）
  const marks = marksCfg[name] || marksCfg[id];
  if (marks && marks.length) {
    const drawn = await ev(`return H.annotate(${JSON.stringify(marks)});`);
    await sleep(120);
    const mb = await c.shot({ clip, quality: q });
    const mfile = `${id}.marked.webp`;
    writeFileSync(join(OUT, mfile), mb);
    Object.assign(entry, { marked_file: mfile, marked_kb: +(mb.length / 1024).toFixed(1), marks: drawn.map(m => ({ ...m, rect: undefined, found: m.found })) });
    if (drawn.some(m => !m.found)) manifest.errors.push(`${id}: 有註記找不到元件 ${JSON.stringify(drawn.filter(m => !m.found))}`);
    await ev('H.unannotate();');
  }
  await ev('H.unmask();');
  await c.setViewport(WIDTH, BASE_H);
  await sleep(250);
  manifest.shots.push(entry);
  log('   saved', file, entry.kb + ' KB', 'q' + q, clip.height + 'px', marks ? '(+marked)' : '');
}

// plotly 圖上真的拖曳框選（日期 → 視窗座標）
async function dragOnChart(graphId, fromDate, toDate, overshootPx = 3) {
  await ev(`const r = H.rect('${graphId}'); window.scrollTo(0, r.y - 160); await H.sleep(300);`);
  const a = await ev(`return H.plotXY('${graphId}', '${fromDate}');`);
  const b = await ev(`return H.plotXY('${graphId}', '${toDate}');`);
  await c.drag(a.x + 1, a.y, Math.min(b.x + overshootPx, b.right + 6), b.y);
  await sleep(1200);
  await mouseAway();
  return { from: [a.x, a.y], to: [b.x, b.y] };
}

function unitsJs() {
  const rows = readFileSync(UNITS_CSV, 'utf8').replace(/^\uFEFF/, '').trim().split(/\r?\n/).slice(1).map(l => l.split(','));
  const U = {}, L = {};
  for (const [tag, desc, unit, role] of rows) { if (role === '製程參數') U[tag] = [unit, desc]; else L[tag] = [tag.replace(/^L1-LAB-/, ''), unit, desc]; }
  return `const UN = ${JSON.stringify({ U, L })};`;
}

async function flow() {
  // ===================== 資料管理：第 1 份 =====================
  await c.send('Page.navigate', { url: BASE + '/' });
  await sleep(2500); await inject();
  await act('打開網頁，左側按「資料管理」；頁首「目前使用者」填 A01', `${IDLE(800)} H.setInput('current-user', '${USER}'); await H.sleep(300); await H.go('資料管理'); return {};`);
  await act('「① 加入另一份資料」選「從本機資料夾匯入（CSV，多個檔併成一份）」', `H.pick('dm-source-kind', '從本機資料夾匯入'); ${IDLE(600)} return {};`);
  await act('「資料夾」貼上放 wide_*.csv 的資料夾，按「列出檔案並讀取欄位」',
    `H.setInput('dm-folder-path', String.raw\`${PI1}\`); await H.sleep(300); H.click('dm-folder-scan'); ${IDLE(1000)}
     ${W(`(H.text('dm-parse-message')||'').includes('檔案清單已就緒') && (H.text('dm-folder-files')||'').includes('wide_')`)} return {};`);
  await act('「預期取樣間隔（秒）」改成 600（先改這格，檔案清單才判斷接不接得上）', `H.setInput('dm-cadence', '600'); ${IDLE(800)} ${W(`!(H.text('dm-folder-files')||'').includes('不同：請先改')`, 60000)} return {};`);
  await shot('dm_folder_list', { step: '資料管理｜從本機資料夾匯入：列出檔案', title: '選「從本機資料夾匯入」、貼資料夾、列出檔案',
    top: 'dm-import-section', bottom: 'dm-parse-message', padTop: 8, maxH: 1300,
    keys: ['dm-folder-root', 'dm-folder-files', 'dm-parse-message'] });

  await act('「確認資料的意義」：資料版本名稱 L1 第1份、時間欄位「時間」、時區 Asia/Taipei、整份資料的固定機台 L1、固定產品 A、操作模式欄位「模式」',
    `H.setv('dm-time', '時間'); H.setv('dm-timezone', 'Asia/Taipei'); H.setInput('dm-machine-fixed', 'L1'); H.setInput('dm-product-fixed', 'A');
     H.setv('dm-mode-col', '模式'); H.setInput('dm-title', 'L1 第1份'); ${IDLE(800)} return {};`);
  await shot('dm_meaning', { step: '資料管理｜確認資料的意義（上半）', title: '名稱、時間欄位、時區、取樣間隔 600、固定機台 L1、模式欄',
    top: { text: '確認資料的意義', tag: 'h3' }, bottom: 'dm-mode-col', padBottom: 24, maxH: 1100,
    keys: ['dm-title', 'dm-cadence', 'dm-machine-fixed', 'dm-product-fixed'] });

  await act('「化驗值欄位」選 L1-LAB-Y1、L1-LAB-Y2；化驗值設定表的「化驗項目名稱」改成 Y1、Y2、單位填 %、ppm；勾「我已對照 PI 匯出設定…」',
    `${unitsJs()} H.setv('dm-y-col', Object.keys(UN.L)); ${IDLE(800)}
     const l = H.props('dm-lab', 'data'); H.set('dm-lab', { data: l.map(r => ({ ...r, item: UN.L[r.source][0], unit: UN.L[r.source][1] })) });
     ${IDLE(800)} H.setv('dm-value-kind-confirm', ['confirmed']); ${IDLE(600)} return { note: '化驗值設定表用程式填（等同雙擊儲存格打字）' };`);
  await shot('dm_lab', { step: '資料管理｜取值方式與化驗值欄', title: '取值方式（預設）＋確認勾選、化驗值欄位與化驗值設定表',
    top: 'dm-value-kind-box', bottom: 'dm-lab', padBottom: 20, maxH: 1250,
    keys: ['dm-lab'] });

  await act('「製程參數 X」選 60 個製程點位（不選時間、模式、化驗值欄）；單位表逐列填單位與點位描述（照 units_L1.csv）',
    `${unitsJs()} H.setv('dm-features', Object.keys(UN.U)); ${IDLE(900)}
     const u = H.props('dm-units', 'data'); H.set('dm-units', { data: u.map(r => ({ ...r, unit: UN.U[r.source][0], description: UN.U[r.source][1] })) });
     ${IDLE(900)} return { note: '單位表用程式填（等同在單位表雙擊儲存格打字，或從 Excel 貼一整欄）' };`);
  await shot('dm_units', { step: '資料管理｜製程參數與單位表', title: '選製程參數、填單位表（一頁 12 列，共 5 頁）',
    top: { text: '製程參數 X', tag: 'label' }, bottom: 'dm-units', padBottom: 12, maxH: 1300,
    keys: ['dm-units'], keyMax: 300 });

  await act('按「合併並保存成一個資料版本」', `H.click('dm-folder-save'); await H.sleep(800);
     ${W(`(H.text('dm-save-message')||'').includes('資料版本已保存') && !H.busy()`)} ${IDLE(1000)} return {};`);
  await shot('dm_saved', { step: '資料管理｜保存後', title: '按「合併並保存成一個資料版本」；保存訊息最上面的「下一步（建品質模型）」與「建品質模型（用化驗值）」鈕',
    top: 'dm-folder-save', bottom: 'dm-build-quality', padTop: 14, padBottom: 70, maxH: 1300,
    keys: ['dm-save-message', 'dm-snapshot-info'] });

  // ===================== 精靈 =====================
  await act('「② 查看已保存的資料」按「建品質模型（用化驗值）」', `H.click('dm-build-quality'); await H.sleep(800);
     ${W(`H.vis(H.g('bwp1')) && !H.busy()`)} ${IDLE(900)} return {};`);
  await act('第①關：產品別填 A、料號別填 P-1（線別已帶 L1），按「載入這份資料」',
    `H.setInput('bw-product', 'A'); H.setInput('bw-part', 'P-1'); await H.sleep(400); H.click('bw-load'); await H.sleep(600);
     ${W(`(H.text('bw-msg1')||'').includes('已載入') && !H.busy()`)} ${IDLE(900)} return {};`);
  await shot('w1_loaded', { step: '精靈 第①關 選資料與標籤', title: '填線別、產品別、料號別，按「載入這份資料」',
    top: { text: '訓練批次品質模型 · 逐步設定', tag: 'h2' }, bottom: { selector: '.pg-wizard-footer' }, padBottom: 12, maxH: 1200,
    keys: ['bw-msg1', 'bw-src-note'] });

  const next = n => `H.click('bw-next'); await H.sleep(700); ${W(`H.vis(H.g('bwp${n}')) && !H.busy()`)} ${IDLE(1200)}`;
  await act('按「下一步」到第②關（整段資料總覽）', `${next(2)} ${W(`document.querySelector('#bw-overview .main-svg') && (H.text('bw-draft-summary')||'').includes('例行化驗')`)} ${IDLE(1200)} return {};`);
  await shot('w2_overview', { step: '精靈 第②關 整段資料總覽（整體）', title: '一進第②關就是整段資料的圖',
    top: { text: '本步要完成什麼' }, bottom: 'bw-draft-summary', padBottom: 10, maxH: 1450, footer: true,
    keys: ['bw-interval-list', 'bw-draft-summary'] });

  const dragged = await dragOnChart('bw-overview', '2025-03-05 08:00', '2025-06-12 23:50');
  const boxes = await ev(`return { s: H.g('bw-box-start').value, e: H.g('bw-box-end').value };`);
  pending.push({ do: `在圖上用滑鼠從 2025-03-05 08:00（調設定值之後）拖到資料最後（真的拖曳：視窗座標 ${dragged.from} → ${dragged.to}）`, sec: 1.5, note: `下面兩格自動填入 ${boxes.s}～${boxes.e}` });
  await shot('w2_drag', { step: '精靈 第②關 在圖上拖曳框選', title: '拖曳後圖上有框、起訖兩格自動填入',
    top: 'bw-overview', bottom: 'bw-interval-list', padTop: 110, padBottom: 12, maxH: 1000, footer: true,
    keys: ['bw-box-start', 'bw-box-end'] });

  await act('起訖兩格改成整點：2025-03-05 08:00、2025-06-13 00:00（不含），按「加入建模區間」',
    `H.setInput('bw-box-start', '2025-03-05 08:00'); H.setInput('bw-box-end', '2025-06-13 00:00'); await H.sleep(500); H.click('bw-add-model'); await H.sleep(700);
     ${W(`(H.text('bw-interval-list')||'').includes('建模區間 1') && !H.busy()`)} ${IDLE(1300)} return {};`);
  await shot('w2_added', { step: '精靈 第②關 加入建模區間後', title: '綠底＝建模區間；清單與批數（最後 2 成留著驗證）跟著重算',
    top: 'bw-overview', bottom: 'bw-draft-summary', padTop: 12, padBottom: 10, maxH: 1400, footer: true,
    keys: ['bw-interval-list', 'bw-draft-summary'] });

  // 2026-11-11 加拍：停機段清單展開、放大再框（工具列的英文按鈕）
  let shortest = null;
  await extra('w2_stops', async () => {
    const r = await act('打開圖下面的「看每一段停機的起訖」', `const d = [...document.querySelectorAll('#bwp2 details')].find(x => x.innerText.includes('看每一段停機的起訖'));
       if (!d) return { timeout: true, cond: '看每一段停機的起訖' }; d.id = '__guide_stops'; d.open = true; await H.sleep(500); ${IDLE(600)}
       const rows = [...d.querySelectorAll('tbody tr')].map(tr => [...tr.querySelectorAll('td')].map(td => td.textContent.trim())).filter(x => x.length >= 4);
       rows.sort((a, b) => parseFloat(a[3]) - parseFloat(b[3]));
       return { rows: rows.length, shortest: rows[0] || null };`);
    shortest = r && r.shortest;
    await shot('w2_stops', { step: '精靈 第②關 停機段摘要與清單', title: '解析度一句、停機段摘要；展開「看每一段停機的起訖」',
      top: { text: '這張圖每條線最多畫', within: 'bwp2', tag: 'p' }, bottom: '__guide_stops', padTop: 12, padBottom: 16, maxH: 900, minH: 300, footer: true,
      keys: [{ text: '這張圖每條線最多畫', within: 'bwp2', tag: 'p' }, { text: '這份資料標了停機', within: 'bwp2', tag: 'p' }, '__guide_stops'] });
    await ev(`const d = document.getElementById('__guide_stops'); if (d) d.open = false; return 1;`);
  });
  await extra('w2_zoom', async () => {
    if (!shortest) throw new Error('沒有讀到停機段（w2_stops 沒做成）');
    const t0 = new Date(shortest[0].replace(' ', 'T') + ':00Z'), t1 = new Date(shortest[1].replace(' ', 'T') + ':00Z');
    const fmt = d => d.toISOString().slice(0, 16).replace('T', ' ');
    const from = fmt(new Date(t0.getTime() - 3 * 86400e3)), to = fmt(new Date(t1.getTime() + 3 * 86400e3));
    const t = Date.now();
    await ev(`const r = document.getElementById('bw-overview').getBoundingClientRect(); window.scrollTo(0, r.top + scrollY - 160); await H.sleep(400); return 1;`);
    await modebar('bw-overview', 'Zoom');
    const dz = await dragOnChart('bw-overview', from, to, 0);
    await ev(`${IDLE(800)} return {};`);
    await modebar('bw-overview', 'Box Select');
    await ev(`${IDLE(600)} return {};`);
    const rng = await ev(`const gd = document.querySelector('#bw-overview .js-plotly-plot') || document.getElementById('bw-overview'); return (gd._fullLayout.xaxis.range || []).map(String);`);
    pending.push({ do: `滑鼠移到圖上，按右上角的放大鏡（Zoom），在圖上從 ${from} 拖到 ${to}（最短那一段停機 ${shortest[0]}～${shortest[1]} 前後各 3 天；真的滑鼠：視窗座標 ${dz.from} → ${dz.to}），再按虛線方框（Box Select）換回框選`,
      sec: +((Date.now() - t) / 1000).toFixed(1), note: `放大後的時間軸範圍 ${rng.join(' ～ ')}` });
    await shot('w2_zoom', { step: '精靈 第②關 放大再框（圖右上角的英文按鈕）', title: '放大鏡（Zoom）放大、虛線方框（Box Select）換回框選、房子（Reset axes）回到整段；短停機看運轉狀態那一格的記號',
      top: 'bw-overview', bottom: 'bw-overview', padTop: 12, padBottom: 12, maxH: 900, footer: true,
      hover: `const q = document.getElementById('bw-overview').getBoundingClientRect(); return { x: q.left + 60, y: q.top + 10 };`,
      keys: [] });
    await modebar('bw-overview', 'Reset axes');
    await mouseAway();
    await ev(`${IDLE(800)} return {};`);
    pending.push({ do: '按最右邊的房子（Reset axes）回到整段', sec: 1 });
  });

  await act('按「下一步」到第③關（60 個參數預設全勾）', `${next(3)} return {};`);
  await shot('w3_params', { core: false, step: '精靈 第③關 選擇製程參數', title: '預設全勾；有「全選」「全不選」',
    top: { text: '本步要完成什麼' }, bottom: 'bwp3', padBottom: 8, maxH: 1000, footer: true, keys: ['bw-step-help'] });

  await act('按「下一步」到第④關，按「切批」', `${next(4)} H.click('bw-cut'); await H.sleep(700);
     ${W(`(H.text('bw-msg4')||'').includes('切出') && !H.busy() && document.querySelector('#bw-cut-table table')`)} ${IDLE(1300)} return {};`);
  await act('表格翻到第 2 頁（2025-03-05 前後：時窗沒有整段落在建模區間的、可用的都看得到）', `const b = document.querySelector('#bw-cut-table .next-page'); if (!b) return { note: '找不到下一頁鈕，維持第 1 頁' }; b.click(); ${IDLE(800)} return {};`);
  await shot('w4_cut', { step: '精靈 第④關 切批結果', title: '每一筆化驗一列：用或不用、為什麼',
    top: { text: '本步要完成什麼' }, bottom: 'bw-cut-table', padBottom: 10, maxH: 1400, footer: true,
    keys: ['bw-msg4'] });

  await act('按「下一步」到第⑤關，統計量用預設的「平均」「標準差」，按「轉換計算」',
    `${next(5)} H.click('bw-convert'); await H.sleep(900);
     ${W(`(H.text('bw-runcharts')||'').includes('轉換完成') && document.querySelectorAll('#bw-runcharts .js-plotly-plot').length > 0 && !H.busy()`)} ${IDLE(1300)} return {};`);
  await act('「圖上要看的製程參數」改選 6 個：L1-FIC-1101.PV、L1-TIC-1201.PV、L1-PIC-1301.PV、L1-TI-1205.PV、L1-TI-1206.PV、L1-FI-1104.PV',
    `H.setv('bw-chart-params', ['L1-FIC-1101.PV','L1-TIC-1201.PV','L1-PIC-1301.PV','L1-TI-1205.PV','L1-TI-1206.PV','L1-FI-1104.PV']); await H.sleep(800);
     ${W(`document.querySelectorAll('#bw-runcharts .js-plotly-plot').length === 6 && (H.text('bw-runcharts')||'').includes('你選的 6 個') && !H.busy()`)} ${IDLE(1300)}
     return { note: '下拉用程式設值（等同點開下拉逐一點選）' };`);
  await shot('w5_convert', { step: '精靈 第⑤關 計算每批特徵', title: '勾統計量、轉換計算、選要看的參數',
    top: { text: '本步要完成什麼' }, bottom: 'bw-runcharts', padBottom: 12, maxH: 1450, footer: true,
    keys: ['bw-runcharts'], keyMax: 300 });

  await act('按「下一步」到第⑥關，按「檢查資料（製程特徵、批長、化驗值、曲線平穩）」',
    `${next(6)} ${W(`document.querySelector('#bw-gold-chart .main-svg')`)} H.click('bw-dqi-btn'); await H.sleep(800);
     ${W(`(H.text('bw-dqi-out')||'').length > 50 && !H.busy()`)} ${IDLE(1200)} return {};`);
  await shot('w6_gold', { step: '精靈 第⑥關 確認合格基準（上半：分割點與化驗值走勢）', title: '分割點已定；化驗值走勢圖可以框選排除',
    top: { text: '本步要完成什麼' }, bottom: 'bw-gold-excluded', padBottom: 16, maxH: 1300, footer: true,
    keys: ['bw-split-note', 'bw-gold-draft'] });
  await shot('w6_check', { core: false, step: '精靈 第⑥關 檢查資料的結果表', title: '按「檢查資料」後每一批一列（✓／⚠）',
    top: { text: '資料檢查', tag: 'h5' }, bottom: 'bw-dqi-out', padBottom: 12, maxH: 1000, footer: true,
    keys: ['bw-dqi-out'], keyMax: 500 });
  await act('「確認依據／紀錄編號」填「化驗紀錄 LAB-2025-練習」、「確認人」填 A01，按「已核對紀錄：確認合格基準」',
    `H.setInput('bw-review-note', '化驗紀錄 LAB-2025-練習'); H.setInput('bw-confirm-by', '${USER}'); await H.sleep(500); H.click('bw-confirm-quality'); await H.sleep(800);
     ${W(`(H.text('bw-eligible-summary')||'').includes('已確認合格基準') && !H.busy()`)} ${IDLE(1200)} return {};`);
  await shot('w6_confirm', { step: '精靈 第⑥關 確認合格基準（下半：填確認依據與確認人、確認）', title: '自動判斷的說明、確認依據、確認人、確認後的結果',
    top: 'bw-auto-summary', bottom: 'bw-eligible-summary', padTop: 16, padBottom: 12, maxH: 1200, footer: true,
    keys: ['bw-auto-summary', 'bw-eligible-summary'] });

  await act('按「下一步」到第⑦關，按「計算關係表與成績」', `${next(7)} H.click('bw-sel-run'); await H.sleep(900);
     ${W(`(H.text('bw-sel-scores')||'').length > 50 && (H.text('bw-sel-relation')||'').length > 50 && H.props('bw-sel-poll','disabled') === true && !H.busy()`, 300000)}
     ${W(`document.querySelectorAll('#bw-pair-out .js-plotly-plot').length >= 2 && !H.busy()`)} ${IDLE(1300)} return {};`);
  await shot('w7_relation', { step: '精靈 第⑦關 參數與化驗值的關係表', title: '只用建模用的批；每個指標的等級相關、前後期同向',
    top: { text: '本步要完成什麼' }, bottom: 'bw-sel-relation', padBottom: 10, maxH: 1300, footer: true,
    keys: ['bw-sel-prog', 'bw-sel-relation'], keyMax: 900 });
  await shot('w7_pair', { step: '精靈 第⑦關 一對一看（兩張圖）', title: '選一個參數與統計量，對著化驗值看時間圖與散佈圖',
    top: { text: '一對一看：一個指標和化驗值', tag: 'h5' }, bottom: 'bw-pair-out', padBottom: 10, maxH: 1450, footer: true,
    keys: ['bw-pair-out'], keyMax: 900 });
  await act('「一對一看」下面打開「看這個參數每一批的數字」', `const d = [...document.querySelectorAll('#bw-pair-out details')].find(x => x.innerText.includes('看這個參數每一批的數字'));
     d.open = true; await H.sleep(600); ${IDLE(600)} return {};`);
  await shot('w7_pair_table', { core: false, step: '精靈 第⑦關 一對一看（每一批的數字表）', title: '只列建模用的批；每頁 20 列、可排序',
    top: { text: '看這個參數每一批的數字', tag: 'summary' }, bottom: { selector: '#bw-pair-out details[open] table, #bw-pair-out details[open] .dash-table-container', nth: 0 },
    padTop: 40, padBottom: 60, maxH: 1100, footer: true, keys: [{ selector: '#bw-pair-out details[open]' }], keyMax: 400 });
  await act('收起數字表；「專家調整」的「從哪一組出發」選「逐步迴歸」、按「帶入這一組的指標」，再多勾「L1-PIC-1301.PV 的平均」，按「重新評分」',
    `const d = [...document.querySelectorAll('#bw-pair-out details')].find(x => x.innerText.includes('看這個參數每一批的數字')); if (d) d.open = false;
     H.setv('bw-sel-from', 'stepwise'); ${IDLE(600)} H.click('bw-sel-from-btn'); ${IDLE(900)}
     H.setv('bw-sel-features', [...H.props('bw-sel-features','value'), 'L1-PIC-1301.PV__mean']); ${IDLE(800)}
     H.click('bw-sel-rescore'); await H.sleep(800);
     ${W(`(H.text('bw-sel-scores')||'').includes('專家（你調的）') && !(H.text('bw-sel-scores')||'').includes('還沒評分') && H.props('bw-sel-poll','disabled') === true && !H.busy()`, 300000)} ${IDLE(1300)}
     return { note: '勾選清單是虛擬捲動的長清單，用程式設值（等同捲到那一列點勾）' };`);
  await shot('w7_scores', { step: '精靈 第⑦關 成績（依時間考）與推薦', title: '五組＋專家那一組並列；推薦句',
    top: { text: '成績（依時間考）', tag: 'h5' }, bottom: { text: '推薦規則（暫定）', within: 'bw-sel-scores' }, padBottom: 10, maxH: 1300, footer: true,
    keys: ['bw-sel-scores'], keyMax: 1600 });
  await act('「採用哪一組建模」維持預設（推薦的「成分迴歸（看化驗值）」），按「建立模型」', `H.click('bw-fit'); await H.sleep(800);
     ${W(`(H.text('bw-fit-out')||'').includes('模型建立完成') && !H.busy()`)} ${IDLE(1200)} return {};`);
  await shot('w7_build', { step: '精靈 第⑦關 專家勾選、採用哪一組、建立模型', title: '候選清單（可選）、專家清單（目前勾了幾個）、採用哪一組、建立模型',
    top: { text: '專家調整：勾選要用的指標', tag: 'h5' }, bottom: 'bw-fit-out', padBottom: 10, maxH: 1900, footer: true,
    keys: ['bw-sel-count', 'bw-sel-group', 'bw-fit-out'], keyMax: 600 });

  await act('按「下一步」到第⑧關，按「驗證（用驗證用的批考一次）」', `${next(8)} H.click('bw-val-run'); await H.sleep(800);
     ${W(`(H.text('bw-val-out')||'').includes('結論') && !H.busy()`)} ${IDLE(1200)} return {};`);
  await shot('w8_validate', { step: '精靈 第⑧關 依時間驗證', title: '一行結論、預測值、和兩個最簡單的猜法比',
    top: { text: '本步要完成什麼' }, bottom: 'bw-val-out', padBottom: 10, maxH: 1450, footer: true,
    keys: ['bw-val-out'], keyMax: 900 });

  await act('按「下一步」到第⑨關；「保存人（必填）」填 A01（模型名稱用預設）', `${next(9)} H.setInput('bw-save-by', '${USER}'); ${IDLE(800)}
     ${W(`document.querySelector('#bw-scoregraph .main-svg')`)} return {};`);
  await shot('w9_save', { step: '精靈 第⑨關 查看結果並保存模型', title: '模型名稱、保存人、三張摘要卡；頁尾按「保存模型」',
    top: { text: '本步要完成什麼' }, bottom: 'bw-score-summary', padBottom: 16, maxH: 1300, footer: true,
    keys: ['bw-analysis-name', 'bw-score-summary'], keyMax: 900 });

  await act('按頁尾「保存模型」（自動跳到「歷史分析」）', `H.click('bw-next'); await H.sleep(900);
     ${W(`(H.text('batch-saved-message')||'').includes('已保存模型') && !H.busy()`)} ${IDLE(1500)} return {};`);
  await shot('ha_saved', { step: '歷史分析｜已保存的模型', title: '「已保存模型 v1」與下一步；報告裡的「這個模型的做法」',
    top: { selector: '.pg-analysis-tools' }, bottom: { text: '建模區間：1 段', within: 'batch-history-report' }, padTop: 16, padBottom: 14, maxH: 1560,
    keys: ['batch-saved-message', 'batch-history-report'], keyMax: 1600 });

  // 2026-11-11 加拍：保存後再進精靈，第⑨關的綠字（同一個分頁會落在上一次的第⑨關）
  await extra('w9_saved', async () => {
    await act('（另拍）左側「歷史分析」→ 按「訓練批次品質模型」→ 按「逐步設定批次品質模型」，回到精靈', `await H.go('歷史分析'); H.click('home-build-batch'); await H.sleep(900); ${IDLE(800)}
       H.click('bq-advanced'); await H.sleep(900);
       ${W(`H.vis(H.g('bwp9')) && (H.text('bw-finish-message')||'').includes('已保存為模型') && !H.busy()`, 60000)} ${IDLE(800)} return {};`);
    await shot('w9_saved', { core: false, step: '精靈 第⑨關 保存後再進來', title: '保存成功的綠字：存成第幾版、再按會怎樣',
      top: { text: '最後一步：保存模型' }, bottom: 'bw-finish-message', padTop: 60, padBottom: 40, maxH: 700, minH: 300, footer: true,
      keys: ['bw-finish-message'] });
  });

  // ===================== 資料管理：第 2 份（測試用） =====================
  { const t = Date.now(); await c.send('Page.reload'); await sleep(3000); await inject();
    await ev(`${IDLE(800)} H.setInput('current-user', '${USER}'); await H.go('資料管理'); return {};`);
    pending.push({ do: '按 F5 重新整理（指南 3.4）；頁首「目前使用者」再填一次 A01；左側「資料管理」', sec: +((Date.now() - t) / 1000).toFixed(1) }); }
  await act('選「從本機資料夾匯入」，貼第 2 份的資料夾，按「列出檔案並讀取欄位」',
    `H.pick('dm-source-kind', '從本機資料夾匯入'); ${IDLE(600)} H.setInput('dm-folder-path', String.raw\`${PI2}\`); await H.sleep(300); H.click('dm-folder-scan'); ${IDLE(1000)}
     ${W(`(H.text('dm-parse-message')||'').includes('檔案清單已就緒') && (H.text('dm-prefill-note')||'').includes('帶入')`)} return {};`);
  await shot('dm2_prefill', { core: false, step: '資料管理｜第 2 份：帶入第 1 份的欄位設定', title: '表頭相同時自動帶入，要逐欄核對',
    top: { text: '確認資料的意義', tag: 'h3' }, bottom: 'dm-prefill-note', padBottom: 12, maxH: 900,
    keys: ['dm-prefill-note'] });
  await act('名稱 L1 第2份、預期取樣間隔 600、固定機台 L1、固定產品 A（這幾格不會帶入）；勾取值方式的確認與「我已逐欄核對帶入的…」；按「合併並保存成一個資料版本」',
    `H.setInput('dm-title', 'L1 第2份'); H.setInput('dm-cadence', '600'); H.setInput('dm-machine-fixed', 'L1'); H.setInput('dm-product-fixed', 'A'); ${IDLE(800)}
     H.setv('dm-value-kind-confirm', ['confirmed']); H.setv('dm-prefill-confirm', ['confirmed']); ${IDLE(700)}
     H.click('dm-folder-save'); await H.sleep(800); ${W(`(H.text('dm-save-message')||'').includes('資料版本已保存') && !H.busy()`)} ${IDLE(1000)} return {};`);
  await shot('dm2_saved', { core: false, step: '資料管理｜第 2 份（測試用）保存後', title: '帶入設定的核對勾選、保存訊息',
    top: 'dm-prefill-box', bottom: 'dm-save-message', padTop: 30, padBottom: 14, maxH: 1100,
    keys: ['dm-prefill-note', 'dm-save-message'], keyMax: 600 });

  // ===================== 驗證頁 =====================
  await act('左側「歷史分析」→ 按「用已存模型驗證其他資料」', `await H.go('歷史分析'); H.click('nav-batchaudit'); await H.sleep(900);
     ${W(`(H.text('ba-model-info')||'').includes('這個模型的做法') && !H.busy()`)} ${IDLE(1000)} return {};`);
  await shot('va_model', { step: '驗證頁 ① 選模型', title: '預設選最新的模型；下面寫這個模型需要什麼、這個模型的做法',
    top: { text: '用已存模型驗證其他資料', tag: 'h2' }, bottom: 'ba-model-info', padBottom: 14, maxH: 1300,
    keys: ['ba-model-info'], keyMax: 900 });
  await act('② 資料來源選「L1 第2份」（機台 L1、化驗項目 Y1、三格標籤自動帶模型的值），按「載入這份資料」',
    `const o = (H.props('ba-dataset','options')||[]).find(x => x.label.startsWith('L1 第2份')); H.setv('ba-dataset', o.value); ${IDLE(900)}
     H.click('ba-load'); await H.sleep(800); ${W(`(H.text('ba-load-msg')||'').includes('已載入') && !H.busy()`)} ${IDLE(1200)} return {};`);
  await shot('va_data', { step: '驗證頁 ② 選資料（＋③ 參數對應的開頭）', title: '選第 2 份資料、載入；③ 同名參數自動對上',
    top: { text: '② 選資料', tag: 'h4' }, bottom: 'ba-map-table', padBottom: 0, maxH: 1050,
    keys: ['ba-source-note', 'ba-load-msg'] });

  const dr2 = await dragOnChart('ba-overview', '2025-06-13 00:00', '2025-10-20 23:50');
  const bx2 = await ev(`return { s: H.g('ba-box-start').value, e: H.g('ba-box-end').value };`);
  pending.push({ do: `④ 在圖上用滑鼠拖曳框出第 2 份的整段（視窗座標 ${dr2.from} → ${dr2.to}）`, sec: 1.5, note: `兩格自動填入 ${bx2.s}～${bx2.e}` });
  await act('起訖改成 2025-06-13 00:00、2025-10-21 00:00，按「加入要驗證的時段」',
    `H.setInput('ba-box-start', '2025-06-13 00:00'); H.setInput('ba-box-end', '2025-10-21 00:00'); await H.sleep(500); H.click('ba-add-period'); await H.sleep(800);
     ${W(`(H.text('ba-interval-list')||'').includes('時段 1') && !H.busy()`)} ${IDLE(1300)} return {};`);
  await shot('va_period', { step: '驗證頁 ④ 選時段', title: '綠底＝要驗證的時段；藍底、橘底＝模型建模與驗證用的批的期間',
    top: { text: '④ 選時段', tag: 'h4' }, bottom: 'ba-draft-summary', padBottom: 12, maxH: 1450,
    keys: ['ba-period-help', 'ba-interval-list', 'ba-draft-summary'] });

  await act('⑤ 按「驗證這段資料」', `H.click('ba-run'); await H.sleep(800); ${W(`(H.text('ba-out')||'').includes('這次的資料') && !H.busy()`)}
     ${W(`document.querySelector('#ba-graph .main-svg')`)} ${IDLE(1300)} return {};`);
  await shot('va_result', { step: '驗證頁 ⑤ 驗證這段資料', title: '最上面兩行並列：建模時的驗證、這次的資料',
    top: { text: '⑤ 驗證這段資料', tag: 'h4' }, bottom: 'ba-out', padBottom: 10, maxH: 1300,
    keys: ['ba-out'], keyMax: 1000 });
  // 2026-11-11 加拍：⑤ 下面的走勢圖與「選一批看細節」
  await extra('va_chart', async () => {
    await shot('va_chart', { core: false, step: '驗證頁 ⑤ 下面的走勢圖', title: '每一批的化驗值與預測值；下拉選一批看細節',
      top: 'ba-graph', bottom: 'ba-inspect', padTop: 12, padBottom: 30, maxH: 900, minH: 300, keys: [] });
  });

  await act('⑥「保存人（必填）」填 A01（名稱不填），按「保存這次驗證」', `H.setInput('ba-save-by', '${USER}'); ${IDLE(600)} H.click('ba-save'); await H.sleep(900);
     ${W(`(H.text('ba-save-msg')||'').includes('已保存這次驗證') && !H.busy()`)} ${IDLE(1000)} return {};`);
  await shot('va_saved', { step: '驗證頁 ⑥ 保存這次驗證', title: '保存後的訊息；到「歷史分析」可以重新打開',
    top: { text: '⑥ 保存這次驗證', tag: 'h4' }, bottom: 'ba-save-msg', padTop: 30, padBottom: 30, maxH: 700, minH: 300,
    keys: ['ba-save-msg'] });
}

// ---------------------------------------------------------------- 主程式
mkdirSync(OUT, { recursive: true });
for (const f of readdirSync(OUT)) if (/\.(webp|png)$/.test(f) || f === 'manifest.json') unlinkSync(join(OUT, f));
if (existsSync(PROFILE)) rmSync(PROFILE, { recursive: true, force: true });
let ok = false;
try {
  log('launch Edge (headless), profile', '<work>/edge_profile');
  await launchEdge({ exe: EXE, profile: PROFILE, port: CDP_PORT, width: WIDTH, height: BASE_H });
  c = await Cdp.connect(CDP_PORT);
  await c.send('Page.enable'); await c.send('Runtime.enable');
  await c.setViewport(WIDTH, BASE_H);
  await flow();
  ok = true;
} catch (e) {
  manifest.errors.push('流程中斷：' + (e && e.stack || e));
  log('ERROR', e && e.message);
  try { if (c) writeFileSync(join(OUT, 'error_at_failure.png'), await c.shot({ format: 'png' })); } catch { /* 截不到 */ }
} finally {
  manifest.total_sec = +((Date.now() - t0run) / 1000).toFixed(1);
  manifest.ok = ok && manifest.errors.length === 0;
  writeFileSync(join(OUT, 'manifest.json'), JSON.stringify(manifest, null, 1));
  try { if (c) c.close(); } catch { /* 已關 */ }
  const closed = await closeBrowser(CDP_PORT);
  await sleep(1500);
  const r = spawnSync('powershell.exe', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', join(GUIDE, 'stop.ps1'), '-what', 'edge', '-work', WORK], { encoding: 'utf8' });
  log('Browser.close', closed, '| leftover msedge:', (r.stdout || '').trim().replace(/\s+/g, ' '));
  log(ok ? 'DONE' : 'FAILED', manifest.shots.length, 'shots', manifest.errors.length, 'errors', manifest.total_sec + 's');
}
process.exit(ok ? 0 : 1);
