"""D2（施工圖 W1b 第 2.3 版）：從本機資料夾匯入、同表頭多檔併成一個資料版本（後端）。

WHY 總述（Rule 9）：資料管理的上傳一個檔最多 10 MB、10 萬列；10 分鐘一筆 60 個點位約 4.5 個月就滿，2 年要切成好幾份資料版本，
建模只能用其中一份。這一批讓 2 年併成一份，直接拿去建品質模型。這些測試在下列任一情況回來時必須失敗：接錯順序、漏列、重複列、
化驗配錯檔；內容不同的重疊被系統默默留一份；內容相同的重疊沒合併或算兩次；同一組檔因為檔名或資料夾不同分裂成兩個版本；
讀到指定資料夾以外的檔；大檔不先擋就把電腦拖垮；預覽之後檔變了還照存；合併版本進了連續監控、默默取到別的檔的列。

新名稱（create_folder_snapshot、FolderImportProblem…）一律在測試裡才取（``dw.xxx``），未改的程式上各自紅，不會收集失敗。
匯入根目錄一律 monkeypatch 設在 tmp_path 底下，資料工作區和它並列（根目錄落在工作區裡面會被擋）；junction、symlink 只建在
tmp_path 底下、指向 tmp_path 底下，用完在 finally 拿掉。
"""
import io
import json
import math
import os
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd
import pytest

import health_index.deploy.data_workspace as dw
from health_index.deploy import workspace_datasets as wsd
from p011_fixtures import FEATURES, UNITS, fx3_clean, fx3_frame, spec

PARSE = dict(sheet=None, header_row=1, encoding='utf-8-sig', delimiter=',')
ZONE = 'Asia/Taipei'


# ---------------- helpers ----------------
def _decl(item='', unit='%', invalid_codes='-9999'):
    return dict(item=item, unit=unit, spec_low=None, spec_high=None, invalid_codes=invalid_codes, description='')


def _frame(n=300, **lab_cells):
    """fx3 的前 n 列（台灣時間、每分鐘一筆、機台 R-101）＋化驗值欄（{欄: {列位置: 文字}}，其餘空白）。"""
    f = fx3_frame(fx3_clean()[:n])
    for col, cells in lab_cells.items():
        values = [''] * n
        for i, text in cells.items():
            values[i] = text
        f[col] = values
    return f


def _box(tmp_path, monkeypatch, tag='w'):
    """一個資料工作區＋一個匯入根目錄（並列；根目錄落在工作區裡面會被擋）。回 (工作區, 根目錄)。"""
    base = tmp_path / tag
    root = base / 'import'
    root.mkdir(parents=True)
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', str(root))
    return dw.DataWorkspace(base / 'hi_data' / 'workspace'), root


def _put(folder, name, frame, **csv):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(frame.to_csv(index=False, **csv).encode('utf-8-sig'))
    return path


def _expect(folder, pattern='*.csv'):
    return [dict(name=p.name, size=p.stat().st_size, sha256=dw._digest(p.read_bytes())) for p in sorted(folder.glob(pattern))]


def _save(w, folder, mapping, pattern='*.csv', **kw):
    return w.create_folder_snapshot(str(folder), pattern, mapping, expect=_expect(folder, pattern), **kw)


def _up(path):
    return dw._digest((dw._digest(path.read_bytes()) + '.csv').encode())


def _ns(i):
    """fx3 第 i 列的 UTC 奈秒（台灣時間 08:00 起每分鐘一筆）。"""
    return pd.Timestamp('2026-09-01 00:00', tz='UTC').value + int(i) * 60 * 10**9


def _member(w, rec, name):
    with zipfile.ZipFile(w.root / rec['data_path']) as z, z.open(name) as fh:
        return np.lib.format.read_array(io.BytesIO(fh.read()), allow_pickle=False)


def _members(w, rec):
    with zipfile.ZipFile(w.root / rec['data_path']) as z:
        return {n: z.read(n) for n in z.namelist()}


def _sealed(w, suffix):
    return list((w.root / 'artifacts').glob('*' + suffix))


def _whole(w, frame, mapping, name='whole.csv', **kw):
    return w.create_snapshot(w.upload(name, frame.to_csv(index=False).encode())['id'], mapping, **kw)


def _process(w, rec):
    return w.read_snapshot(rec['id'])[1]


def _lab(w, rec):
    return dw.read_lab(rec, (w.root / rec['data_path']).read_bytes())


def _no_row(frame):
    return frame.drop(columns='source_row').reset_index(drop=True)


def _no_lab_key(frame, *also):
    return frame.drop(columns=['source_row', *also]).reset_index(drop=True)


def _names(w, rec):
    return [w._get('uploads', u)['filename'] for u in rec['sources']]


def _assert_points_back(w, rec):
    """逐列核：資料檔每一列的 (sources[source_file], source_row) 都指回原檔那一列（時間與各參數相同）；化驗表也是。讀回的製程表
    沒有 source_file，只有直接讀成員才核得到（W1b §2.6 V1）。"""
    tables, raws = {}, {}
    for i, up in enumerate(rec['sources']):
        raw = dw.read_table(w._bytes(w._get('uploads', up)), '.csv', max_rows=None)
        raws[i] = raw
        tables[i] = dw.normalize_frame(raw, rec['mapping'], max_rows=None)[0].set_index('source_row')
    sf, sr, ts = (_member(w, rec, f'process__{k}.npy') for k in ('source_file', 'source_row', 'timestamp'))
    assert set(np.unique(sf).tolist()) <= set(range(len(rec['sources'])))
    assert len({(int(a), int(b)) for a, b in zip(sf, sr)}) == len(sf)
    features = rec['mapping']['features']
    xs = [_member(w, rec, f'process__x__{j:04d}.npy') for j in range(len(features))]
    for i in range(len(sf)):
        row = tables[int(sf[i])].loc[int(sr[i])]
        assert row['timestamp'].value == ts[i]
        for j, c in enumerate(features):
            assert (np.isnan(xs[j][i]) and np.isnan(row[c])) or xs[j][i] == row[c], (i, c)
    lab_sf, lab_sr, lab_t, lab_v, lab_s = (_member(w, rec, f'lab__{k}.npy')
                                           for k in ('source_file', 'source_row', 'sample_time', 'value', 'status'))
    items = _member(w, rec, 'lab__item__values.npy')[_member(w, rec, 'lab__item__codes.npy')]
    column = {d['item']: c for c, d in (rec['mapping'].get('lab') or {}).items()}
    for i in range(len(lab_sf)):
        raw = raws[int(lab_sf[i])]
        text = dict(zip(raw.attrs['source_rows'], raw[column[str(items[i])]]))[int(lab_sr[i])]
        assert tables[int(lab_sf[i])].loc[int(lab_sr[i])]['timestamp'].value == lab_t[i]
        if lab_s[i] == 0:
            assert float(text) == lab_v[i]
        else:
            assert np.isnan(lab_v[i])


def _no_paths(w, *paths):
    with w._connect() as con:
        uploads = [r['body'] for r in con.execute('SELECT body FROM uploads')]
        bodies = uploads + [r['body'] for r in con.execute('SELECT body FROM snapshots')]
    for body in bodies:
        for p in paths:
            assert str(p) not in body and json.dumps(str(p), ensure_ascii=False)[1:-1] not in body, body[:200]
    for body in uploads:
        name = json.loads(body)['filename']
        assert name == Path(name).name


def _problem(kind, call, *args, **kw):
    with pytest.raises(dw.FolderImportProblem) as caught:
        call(*args, **kw)
    assert caught.value.kind == kind, str(caught.value)
    return caught.value


def _strict(rec_frame):
    for _machine, group in rec_frame.groupby('machine_id'):
        assert (np.diff(group['timestamp'].astype('int64').to_numpy()) > 0).all()


# ---------------- T-W1b-1 ----------------
def test_folder_merge_equals_one_big_file_and_every_row_points_back_to_its_file(tmp_path, monkeypatch):
    """T-W1b-1 WHY：多檔併一版的目的就是「和一整份一樣」：接錯順序、漏列、重複列、化驗配錯檔，品質模型就建在錯的資料上；原檔
    要留一份才能追溯與搬家。source_file 現在沒有程式讀，但之後連續監控要靠它分辨「哪個檔的第幾列」：排序時沒跟著排，現在的讀法
    看不出來（讀回的製程表沒有這一欄；W1b §2.6 V1：2,880／8,640 列指錯，read_snapshot 照樣逐位相同），已存的資料版本也改不回來，
    所以要直接核成員。本機路徑常含線名，報告的 JSON 會帶著整份紀錄，不能寫進去。
    既有測試沒有覆蓋這一點（D1 只有單檔；一台機台時排序那一步從來不會執行，所以另有兩台機台的情境）。"""
    # (A) 一台機台；檔名故意和時間順序相反
    w, root = _box(tmp_path, monkeypatch, 'a')
    f = _frame(300, Y1={5: '98.5', 150: '97.125', 250: '96.5'})
    mapping = spec(lab={'Y1': _decl(item='純度')})
    folder = root / 'L1'
    paths = {'c.csv': _put(folder, 'c.csv', f.iloc[:100]), 'a.csv': _put(folder, 'a.csv', f.iloc[100:200]),
             'b.csv': _put(folder, 'b.csv', f.iloc[200:300])}
    rec = _save(w, folder, mapping)
    whole = _whole(w, f, mapping)
    assert len(rec['sources']) == 3 and w.source_names(rec) == ['c.csv', 'a.csv', 'b.csv']
    pd.testing.assert_frame_equal(_no_row(_process(w, rec)), _no_row(_process(w, whole)), check_exact=True)
    pd.testing.assert_frame_equal(_no_lab_key(_lab(w, rec), 'source_file'), _no_lab_key(_lab(w, whole), 'source_file'),
                                  check_exact=True)
    for key in ('rows', 'start', 'end', 'machines', 'products', 'invalid_x', 'cadence_breaks'):
        assert rec['summary'][key] == whole['summary'][key], key
    assert rec['summary']['lab']['純度']['samples'] == whole['summary']['lab']['純度']['samples'] == 3
    for up, name in zip(rec['sources'], ['c.csv', 'a.csv', 'b.csv']):
        stored = w._get('uploads', up)
        assert stored['filename'] == name and w._bytes(stored) == paths[name].read_bytes()
    _assert_points_back(w, rec)
    _no_paths(w, folder, root)

    # (B) 兩台機台、時間交錯：L1 的前後兩段夾著 L2；接好要排序，source_file 要跟著排
    w, root = _box(tmp_path, monkeypatch, 'b')
    folder = root / 'two'
    f = _frame(200, Y1={5: '91.5', 150: '92.5'})
    l1, l2 = f.assign(機台='L1'), f.iloc[:100].assign(機台='L2')
    _put(folder, 'A.csv', l1.iloc[:100])
    _put(folder, 'B.csv', l2)
    _put(folder, 'C.csv', l1.iloc[100:])
    rec = _save(w, folder, mapping)
    assert 'overlaps' not in rec and len(rec['sources']) == 3
    frame = _process(w, rec)
    assert (np.diff(frame['timestamp'].astype('int64').to_numpy()) >= 0).all()
    assert _names(w, rec)[-1] == 'C.csv'  # A、B 最早的時間相同，先後看上傳 id，不斷言誰在前（審查 A 第 2 輪）
    _assert_points_back(w, rec)
    _no_paths(w, folder, root)
    one = _whole(w, pd.concat([l1, l2], ignore_index=True), mapping, name='one.csv')
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(w.root))
    wsd.clear_cache()
    for k in (1, 2):
        merged_ds = wsd.build(wsd.dataset_name(rec['id'], k))[0].frame
        one_ds = wsd.build(wsd.dataset_name(one['id'], k))[0].frame
        pd.testing.assert_frame_equal(_no_row(pd.DataFrame(merged_ds)), _no_row(pd.DataFrame(one_ds)), check_exact=True)
    assert rec['summary']['cadence_breaks'] == one['summary']['cadence_breaks'] == 0
    wsd.clear_cache()

    # (C) 表頭不在第 1 列、分隔符不是逗號（現在綠，守的是之後改壞：這條路讀整個檔時寫死第 1 列或逗號，這種檔就讀錯或存不下）
    w, root = _box(tmp_path, monkeypatch, 'c')
    f = _frame()

    def with_notes(part):
        return ('匯出說明\n第二行說明\n' + part.to_csv(index=False, sep=';')).encode('utf-8-sig')
    folder = root / 'semi'
    folder.mkdir()
    (folder / 'a.csv').write_bytes(with_notes(f.iloc[:100]))
    (folder / 'b.csv').write_bytes(with_notes(f.iloc[100:]))
    rec = _save(w, folder, spec(), header_row=3, delimiter=';')
    whole = w.create_snapshot(w.upload('whole.csv', with_notes(f))['id'], spec(), sheet=None, header_row=3, encoding='utf-8-sig', delimiter=';')
    pd.testing.assert_frame_equal(_no_row(_process(w, rec)), _no_row(_process(w, whole)), check_exact=True)
    assert rec['parse'] == dict(sheet=None, header_row=3, encoding='utf-8-sig', delimiter=';')
    rows = _member(w, rec, 'process__source_row.npy')
    assert rows[0] == rows[100] == 4 and rows[99] == 103  # 原檔列號要算進表頭前面的那兩列

    # (D) 摘要逐鍵＝整份上傳，只差 first_rows（W1b §4.3；現在綠，守的是之後改壞：合併摘要有一項算錯，保存訊息與品質建模看到的數字就和資料對不上，
    # 而前面只比了幾個鍵）。資料故意讓每一項逐檔算會算錯：每個檔的連續段長度不同、超限值各在不同檔、化驗有效值只在中間的檔、產品換過、有批號欄
    w, root = _box(tmp_path, monkeypatch, 'd')
    values = fx3_clean()
    values[20:23, 0] = -9999
    values[120:125, 0] = -9999
    values[[30, 130, 230], 1] = [2000, 5000, 1500]  # 跳很大，不是「逐步越過」，不必勾確認
    f = fx3_frame(values)
    f['批號'] = ['C1'] * 150 + ['C2'] * 150
    f.loc[200:, '產品'] = 'B'
    y = [''] * 300
    for i, text in {10: '-9999', 110: '91.5', 150: '92.5', 210: '-9999', 220: '-9999'}.items():
        y[i] = text
    f['Y1'] = y
    mapping = spec(lab={'Y1': _decl(item='純度')}, invalid_codes={'FEED': [-9999]}, valid_ranges={'TEMP': [None, 1000]}, campaign_column='批號')
    _put(root / 'x', 'a.csv', f.iloc[:100])
    _put(root / 'x', 'b.csv', f.iloc[100:200])
    _put(root / 'x', 'c.csv', f.iloc[200:])
    summary = _save(w, root / 'x', mapping)['summary']
    whole = _whole(w, f, mapping)['summary']
    assert _summary_without_first_rows(summary) == _summary_without_first_rows(whole)
    # 上面那行相等不夠：這些數字要真的出現（資料沒有觸發到某一項時，上面那行會空轉）
    declared, lab = summary['declared_invalid'], summary['lab']['純度']
    assert declared['FEED']['longest_run'] == 5 and declared['TEMP']['out_of_range_values'] == [1500.0, 5000.0]
    assert summary['products'] == ['A', 'B'] and summary['event_context'] == 'provided'
    assert lab['codes'] == {'-9999': 3} and lab['samples'] == 2 and lab['blank'] == 295
    assert lab['first'] == whole['lab']['純度']['first'] is not None and lab['last'] == whole['lab']['純度']['last'] is not None


# ---------------- T-W1b-2 ----------------
def test_overlaps_are_classified_compared_and_merged_or_chosen_never_silently(tmp_path, monkeypatch):
    """T-W1b-2 WHY：使用者 2026-11-06 選 Q3 (b)＋可以選：內容相同時自動合併省事，但「相同」要真的每一欄都一樣，不然就是替使用者
    猜；內容不同時一定要人選，沒選完不能存，否則會默默留到錯的那一份（例如重新匯出時改過值）；格點錯開的兩份不會撞到同一時刻，
    只比時刻會讓兩份交錯成一張亂掉的表；開頭相同時（重轉之後舊的長檔還在）第二版會給出 --end "短檔自己的開頭"，配對要和給的先後
    無關；3 個以上的檔兩兩選，選法會互相矛盾，那段可能一份都不剩；選完之後改了時區或換了檔，舊的選擇對的是另一段；overlaps 的
    時間寫法在身分裡，沒有定死的話日後重構一改，同一組檔、同一組選擇就變另一個資料版本；要人選時不寫哪一欄不同，現場只能猜；比對
    把不相干的檔也留在記憶體，8 GB 的電腦會跑不動；一個中間有洞的檔加一個補洞的檔不是真的衝突；rows 在身分裡，兩邊列數相等的資料
    看不出取錯邊；機台欄選錯時每台機台讀一次要等很久。既有 _order_problem 的測試只管同一個檔內。"""
    base = _frame()
    mapping = spec()

    # (A) 頭尾重疊、內容相同：自動只留排前面的
    w, root = _box(tmp_path, monkeypatch, 'A')
    a, b = _put(root / 'x', 'wide_a.csv', base.iloc[:120]), _put(root / 'x', 'wide_b.csv', base.iloc[100:])
    rec = _save(w, root / 'x', mapping)
    assert rec['overlaps'] == [dict(machine='R-101', keep=_up(a), drop=_up(b), start='2026-09-01T01:40:00+00:00',
                                    end='2026-09-01T01:59:00+00:00', rows=20, same=True)]
    whole = _whole(w, base, mapping)
    pd.testing.assert_frame_equal(_no_row(_process(w, rec)), _no_row(_process(w, whole)), check_exact=True)
    lines = dw.overlap_lines(rec, {_up(a): 'wide_a.csv', _up(b): 'wide_b.csv'}, ZONE)
    assert any('重疊 2026-09-01 09:40～2026-09-01 09:59（20 列），內容相同，只留一份（留 wide_a.csv）' in s for s in lines), lines

    # (B) 內容不同（第二個檔整份時間加 30 秒，格點錯開）：不選不能存；選哪一份，交集就只有哪一份的列
    w, root = _box(tmp_path, monkeypatch, 'B')
    shifted = base.iloc[100:].copy()
    shifted['時間'] = (pd.to_datetime(shifted['時間']) + pd.Timedelta(seconds=30)).dt.strftime('%Y-%m-%d %H:%M:%S')
    a, b = _put(root / 'x', 'a.csv', base.iloc[:120]), _put(root / 'x', 'b.csv', shifted)
    e = _problem('overlap_choice', _save, w, root / 'x', mapping)
    assert 'a.csv' in str(e) and 'b.csv' in str(e) and '還沒選' in str(e)
    assert w.snapshots() == [] and _sealed(w, '.csv') == []
    key = e.detail[0]['key']
    start, end = pd.Timestamp('2026-09-01 01:40:30', tz='UTC'), pd.Timestamp('2026-09-01 01:59:00', tz='UTC')
    keep_a = _save(w, root / 'x', mapping, overlap_choices={key: _up(a)})
    frame = _process(w, keep_a)
    inside = frame[(frame.timestamp >= start) & (frame.timestamp <= end)]
    assert len(inside) == 19 and (inside.timestamp.dt.second == 0).all()
    assert len(frame) == 120 + 200 - 19 and len(frame[frame.timestamp < start]) == 101
    keep_b = _save(w, root / 'x', mapping, overlap_choices={key: _up(b)})
    frame = _process(w, keep_b)
    inside = frame[(frame.timestamp >= start) & (frame.timestamp <= end)]
    assert len(inside) == 19 and (inside.timestamp.dt.second == 30).all()
    assert len(frame) == 101 + 200 and keep_b['id'] != keep_a['id']
    _strict(frame)

    # (C) 同一個檔複製一份改名（位元組相同）：走捷徑（第二輪不讀），算出來的要和正常路徑相同
    w, root = _box(tmp_path, monkeypatch, 'C')
    a = _put(root / 'x', 'wide.csv', base)
    _put(root / 'x', 'wide - 複製.csv', base)
    rec = _save(w, root / 'x', mapping)
    assert len(rec['sources']) == 1 and rec['sources'] == [_up(a)] and rec['summary']['rows'] == 300
    assert rec['overlaps'] == [dict(machine='R-101', keep=_up(a), drop=_up(a), start=dw._utc_iso(_ns(0)), end=dw._utc_iso(_ns(299)),
                                    rows=300, same=True)]
    assert any('放了兩份（內容一模一樣），只留一份' in s for s in dw.overlap_lines(rec, {_up(a): 'wide.csv'}, ZONE))
    assert dw.quality_only_case(rec) is None

    # (C2) A、B、B 的複本（位元組相同）：A 和兩份 B 各比一次，算出來的是同一處重疊。overlaps 在身分裡，存兩筆相同的紀錄，保存訊息也會印兩次
    # （V2 建議修 1）；commit 後才改，同一組檔會變成另一個資料版本
    w, root = _box(tmp_path, monkeypatch, 'C2')
    a, b = _put(root / 'x', 'a.csv', base.iloc[:120]), _put(root / 'x', 'b.csv', base.iloc[100:])
    (root / 'x' / 'b - 複製.csv').write_bytes(b.read_bytes())
    rec = _save(w, root / 'x', mapping)
    keys = [(o['machine'], o['start'], o['end'], o['keep'], o['drop']) for o in rec['overlaps']]
    assert len(keys) == len(set(keys)) == 2
    assert keys == sorted(keys)  # overlaps 在身分裡：順序要固定，commit 後不能改（只去重不排序由 T-W1b-17 的兩台機台抓；這一句抓反序）
    assert rec['sources'] == [_up(a), _up(b)] and rec['summary']['rows'] == 300
    lines = dw.overlap_lines(rec, {_up(a): 'a.csv', _up(b): 'b.csv'}, ZONE)
    assert len(lines) == len(set(lines)) == 2
    assert _save(w, root / 'x', mapping)['id'] == rec['id']
    (root / 'y').mkdir()
    (root / 'y' / 'z.csv').write_bytes(a.read_bytes())
    for name in ('c1.csv', 'c2.csv'):  # 改名之後兩份 B 排到 A 前面，清單又倒過來給
        (root / 'y' / name).write_bytes(b.read_bytes())
    again = w.create_folder_snapshot(str(root / 'y'), '*.csv', mapping, expect=_expect(root / 'y')[::-1])
    assert again['id'] == rec['id'] and len(w.snapshots()) == 1
    (root / 'x' / 'b - 複製 (2).csv').write_bytes(b.read_bytes())  # 再多放一份：「放了兩份」那幾筆也是同一處，只記一筆
    assert len(_save(w, root / 'x', mapping)['overlaps']) == 2

    # (D) 一個長檔蓋住兩個短檔（不相鄰的那一對也要比）
    w, root = _box(tmp_path, monkeypatch, 'D')
    f1 = _put(root / 'x', 'f1.csv', base)
    _put(root / 'x', 'f2.csv', base.iloc[100:150])
    f3 = _put(root / 'x', 'f3.csv', base.iloc[200:250])
    rec = _save(w, root / 'x', mapping)
    assert rec['sources'] == [_up(f1)] and len(rec['overlaps']) == 2 and rec['summary']['rows'] == 300
    # 被整個拿掉的檔也要封存（現在綠，守的是之後改壞：沒封存的話 overlaps.drop 找不到檔名，畫面只能顯示上傳 id，storage 也核不到它）
    assert w._get('uploads', _up(f3))['filename'] == 'f3.csv' and w._bytes(w._get('uploads', _up(f3))) == f3.read_bytes()
    # 一個長檔＋兩個同一段、位元組不同的短檔（欄順序不同）：留同一個檔、同一段，但拿掉的是不同的檔，是三筆。去重的鍵少了 drop 會併掉一筆，
    # overlaps 在身分裡，commit 後就改不回來
    w, root = _box(tmp_path, monkeypatch, 'D2')
    long_file = _put(root / 'x', 'long.csv', base)
    s1 = _put(root / 'x', 's1.csv', base.iloc[100:150])
    s2 = _put(root / 'x', 's2.csv', base.iloc[100:150][['時間', 'TEMP', 'FEED', 'PRES', '產品', '機台']])
    rec = _save(w, root / 'x', mapping)
    assert len(rec['overlaps']) == 3 and {_up(s1), _up(s2)} <= {o['drop'] for o in rec['overlaps']}
    assert rec['sources'] == [_up(long_file)] and rec['summary']['rows'] == 300

    # (E) 開頭相同、一長一短（短的檔名排前面）：留長的；配對和給的先後、上傳 id 都無關
    w, root = _box(tmp_path, monkeypatch, 'E')
    shorter = _put(root / 'x', 'wide_1short.csv', base.iloc[:60])
    longer = _put(root / 'x', 'wide_2long.csv', base.iloc[:120])
    rec = _save(w, root / 'x', mapping)
    assert rec['sources'] == [_up(longer)] and rec['summary']['rows'] == 120
    assert w._bytes(w._get('uploads', _up(shorter))) == shorter.read_bytes()  # 同 (D)：一列都不剩也要封存
    # 好幾段拼起來才蓋住：mid 的前段被 a 蓋（內容相同）、後段選了 late，沒有一段單獨蓋得住它（現在綠，守的是之後改壞；同 (D)）
    w, root = _box(tmp_path, monkeypatch, 'E3')
    _put(root / 'x', 'a.csv', base.iloc[:101])
    mid = _put(root / 'x', 'mid.csv', base.iloc[50:151])
    late = _put(root / 'x', 'late.csv', base.assign(FEED=base['FEED'] + 1).iloc[101:201])
    key = _problem('overlap_choice', _save, w, root / 'x', mapping).detail[0]['key']
    rec = _save(w, root / 'x', mapping, overlap_choices={key: _up(late)})
    assert _up(mid) not in rec['sources'] and len(rec['overlaps']) == 2 and rec['summary']['rows'] == 201
    assert w._get('uploads', _up(mid))['filename'] == 'mid.csv' and w._bytes(w._get('uploads', _up(mid))) == mid.read_bytes()
    # 第一筆、最後一筆都相同：看上傳 id，不看給的先後（現在綠，守的是之後改壞：先後會跟著檔名變，key 跟著變，選過的重疊就對不上）
    same_span = [dict(k='x', up='u1', first=_ns(0), last=_ns(9)), dict(k='y', up='u2', first=_ns(0), last=_ns(9))]
    assert dw.overlap_pairs(same_span)[0]['a'] == dw.overlap_pairs(same_span[::-1])[0]['a'] == 'x'
    short_span = dict(k='short', first=_ns(0), last=_ns(59))
    long_span = dict(k='long', first=_ns(0), last=_ns(119))
    for ups in (('u1', 'u2'), ('u2', 'u1')):
        for order in (0, 1):
            spans = [dict(short_span, up=ups[0]), dict(long_span, up=ups[1])]
            pairs = dw.overlap_pairs(spans if order == 0 else spans[::-1])
            assert len(pairs) == 1 and pairs[0]['a'] == 'long' and pairs[0]['kind'] == 'same_start'
            fixes = dw.overlap_fixes([dict(pairs[0], same=None)], ZONE, 60)
            assert '--end "2026-09-01 08:00"' not in ' '.join(fixes) and '留你最後一次轉出來的那一個' in ' '.join(fixes)

    # (F) 整個落在裡面、內容不同（只有模式欄不同）：要選；事實句寫哪一欄不同
    w, root = _box(tmp_path, monkeypatch, 'F')
    moded = base.assign(模式='steady')
    f1, f2 = _put(root / 'x', 'f1.csv', moded), _put(root / 'x', 'f2.csv', moded.iloc[100:150].assign(模式='transition'))
    with_mode = spec(mode_column='模式', mode=None)
    e = _problem('overlap_choice', _save, w, root / 'x', with_mode)
    assert '不同的欄：模式（50 列）' in str(e) and '整個落在' in str(e)
    assert w.snapshots() == [] and _sealed(w, '.csv') == []
    key = e.detail[0]['key']
    chose_f2 = _save(w, root / 'x', with_mode, overlap_choices={key: _up(f2)})
    frame = _process(w, chose_f2)
    assert len(frame) == 300 and (frame['mode'].iloc[100:150] == 'transition').all()
    assert (frame['mode'].iloc[:100] == 'steady').all() and (frame['mode'].iloc[150:] == 'steady').all()
    assert chose_f2['overlaps'][0]['rows'] == 50 and chose_f2['overlaps'][0]['same'] is False and len(chose_f2['sources']) == 2
    chose_f1 = _save(w, root / 'x', with_mode, overlap_choices={key: _up(f1)})
    assert chose_f1['sources'] == [_up(f1)] and (_process(w, chose_f1)['mode'] == 'steady').all()
    # 建議（只寫字、不預設）：依重疊的種類與哪幾欄不同，寫第一個符合的
    def hint(kind, diff, *, na=3, nb=3, n_cols=64):
        return dw.overlap_help(dict(kind=kind, diff=diff, n_cols=n_cols, na=na, nb=nb, a='a.csv', b='b.csv'))
    assert '檔案時間比較晚' in hint('same_start', {'模式': 258})
    assert '檔案時間比較晚' in hint('inside', {'FEED': 3})
    for text in (hint('inside', {'模式': 258}), hint('head_tail', {'模式': 258})):
        assert '同一組 OPTS' in text and '開始得比較早' in text and 'a.csv' in text and '檔案時間比較晚' not in text
    many = hint('head_tail', {f'P{i}': 1000 for i in range(60)})
    assert 'PI 匯出設定' in many and '選哪一份都可以' in many
    assert '都沒有選來用' in hint('inside', {'FEED': 3}) and '都沒有選來用' not in many
    assert '選列數較少的那一份' in hint('inside', {}, na=3, nb=5)

    # (G) 備用說明：同一個 a 在兩台機台各和一個檔部分重疊 → 只給一句重轉，用最早的時間
    head_tail = dict(a='a.csv', a_last=_ns(119), inside=False, same_start=False, kind='head_tail', same=None)
    fixes = dw.overlap_fixes([dict(head_tail, b='b.csv', start=_ns(100), end=_ns(119)),
                              dict(head_tail, b='c.csv', start=_ns(110), end=_ns(119))], ZONE, 60)
    assert len(fixes) == 1 and '--end "2026-09-01 09:40"' in fixes[0] and '--end "2026-09-01 09:50"' not in fixes[0]
    assert '移出資料夾' not in fixes[0]  # 只重疊一段不能叫人把整個檔移走
    fixes = dw.overlap_fixes([dict(head_tail, b='b.csv', start=_ns(100), end=_ns(119), same=False)], ZONE, 60)
    assert len(fixes) == 1 and '--end "2026-09-01 09:40"' in fixes[0] and '--start "2026-09-01 10:00"' in fixes[0]
    inside = dict(a='a.csv', b='b.csv', a_last=_ns(299), start=_ns(100), end=_ns(149), inside=True, same_start=False, kind='inside')
    assert dw.overlap_fixes([dict(inside, same=True)], ZONE, 60) == ['b.csv 整個落在 a.csv 的時間範圍裡：把 b.csv 移出資料夾']

    # (H) 同一段時間 3 個以上的檔
    w, root = _box(tmp_path, monkeypatch, 'H1')
    other = base.assign(FEED=base['FEED'] + 1)
    _put(root / 'x', 'f1.csv', base.iloc[:120])
    _put(root / 'x', 'f2.csv', base.iloc[50:200])
    _put(root / 'x', 'f3.csv', other.iloc[90:250])
    e = _problem('overlap', _save, w, root / 'x', mapping)
    assert '3 個檔' in str(e) and '移出資料夾' in str(e)
    assert '選法會互相矛盾' not in str(e)
    # f1、f2 只有交集相同：照舊字「移出其中一個即可」做，被移出的檔多出來的時段就沒了，存出一份較短的資料版本（V2 建議修 2）；其實移出 f3 就沒有衝突
    assert 'f1.csv 和 f2.csv 在這段內容相同；移出前先看檔案清單的時間範圍，被移出的檔多出來的時段就沒有了' in str(e)
    assert '只有 f3.csv 和別的檔不同，移出它就沒有衝突' in str(e) and '移出其中一個即可' not in str(e)
    assert w.snapshots() == [] and _sealed(w, '.csv') == []
    w, root = _box(tmp_path, monkeypatch, 'H2')
    first = _put(root / 'x', 'f1.csv', base.iloc[:120])
    _put(root / 'x', 'f2.csv', base.iloc[50:120])
    _put(root / 'x', 'f3.csv', base.iloc[90:120])
    rec = _save(w, root / 'x', mapping)
    assert rec['sources'] == [_up(first)] and rec['summary']['rows'] == 120
    w, root = _box(tmp_path, monkeypatch, 'H3')  # 三個檔只交在一列（第 100 列），內容兩兩不同：同一時刻先算開始，才抓得到
    _put(root / 'x', 'f1.csv', base.iloc[:101])
    _put(root / 'x', 'f2.csv', other.iloc[50:151])
    _put(root / 'x', 'f3.csv', base.assign(FEED=base['FEED'] + 2).iloc[100:201])
    e = _problem('overlap', _save, w, root / 'x', mapping)
    assert w.snapshots() == [] and _sealed(w, '.csv') == []
    assert '只有' not in str(e) and '在這段內容相同' not in str(e)  # 兩兩都不同：點名誰都不對
    w, root = _box(tmp_path, monkeypatch, 'H4')  # 只有 f1、f3 這一對不同（第 60 列，不在 f2 裡）：移出哪一個都解得開，不能只點名其中一個
    changed = base.copy()
    changed.loc[60, 'FEED'] += 1
    _put(root / 'x', 'f1.csv', base.iloc[:121])
    _put(root / 'x', 'f2.csv', base.iloc[100:110])
    _put(root / 'x', 'f3.csv', changed.iloc[50:200])
    e = _problem('overlap', _save, w, root / 'x', mapping)
    assert '只有' not in str(e) and 'f1.csv 和 f2.csv、f3.csv 和 f2.csv 在這段內容相同' in str(e)
    # A、B、B′（B′ 是 B 的複本，B 和 A 不同）：其實只是放了兩份。點名「只有 A 不同」會叫人移出真正有資料的 A，照做少掉 A 多出來的時段；先移出一份複本就不會少資料
    w, root = _box(tmp_path, monkeypatch, 'H5')
    _put(root / 'x', 'a.csv', other.iloc[:150])
    b = _put(root / 'x', 'b.csv', base.iloc[100:250])
    (root / 'x' / 'c.csv').write_bytes(b.read_bytes())
    e = _problem('overlap', _save, w, root / 'x', mapping)
    assert 'b.csv 和 c.csv 是同一個檔放了兩份，先移出其中一個，不會少資料' in str(e)
    assert '只有' not in str(e) and '在這段內容相同' not in str(e) and '其他檔移出前先看檔案清單的時間範圍' in str(e)
    assert w.snapshots() == [] and _sealed(w, '.csv') == []

    # (I) 對不上的選擇（例如改了時區之後的舊選擇）
    w, root = _box(tmp_path, monkeypatch, 'I')
    a, b = _put(root / 'x', 'a.csv', base.iloc[:120]), _put(root / 'x', 'b.csv', other.iloc[100:])
    e = _problem('overlap_changed', _save, w, root / 'x', mapping, overlap_choices={'R-101|x|y|z|w': _up(a)})
    assert '重新按「比對重疊的內容」' in str(e) and w.snapshots() == [] and _sealed(w, '.csv') == []
    key = _problem('overlap_choice', _save, w, root / 'x', mapping).detail[0]['key']
    _problem('overlap_changed', _save, w, root / 'x', mapping, overlap_choices={key: 'not-one-of-the-two'})

    # (J) 每一欄：沒選來用的一欄在交集裡不同，也算內容不同
    w, root = _box(tmp_path, monkeypatch, 'J')
    noted = base.assign(備註='')
    _put(root / 'x', 'a.csv', noted.iloc[:120])
    _put(root / 'x', 'b.csv', noted.iloc[100:].assign(備註='x'))
    e = _problem('overlap_choice', _save, w, root / 'x', mapping)
    assert '不同的欄：備註（20 列）' in str(e)

    # (K) a 在交集 0 列：一個中間有洞的檔加一個補洞的檔，不是衝突
    w, root = _box(tmp_path, monkeypatch, 'K')
    holed = pd.concat([base.iloc[:100], base.iloc[150:]], ignore_index=True)
    _put(root / 'x', 'f1.csv', holed)
    _put(root / 'x', 'f2.csv', base.iloc[100:150])
    rec = _save(w, root / 'x', mapping)
    frame = _process(w, rec)
    assert 'overlaps' not in rec and len(frame) == 300 and len(rec['sources']) == 2
    _strict(frame)
    items = w.folder_overlaps(str(root / 'x'), '*.csv', mapping, expect=_expect(root / 'x'))
    assert len(items) == 1 and items[0]['conflict'] is False and items[0]['na'] == 0
    w, root = _box(tmp_path, monkeypatch, 'K3')  # 3 個檔：後兩個的交集內容相同，外框算 3 個檔但沒有衝突
    _put(root / 'x', 'f1.csv', holed)
    _put(root / 'x', 'f2.csv', base.iloc[100:130])
    _put(root / 'x', 'f3.csv', base.iloc[120:150])
    rec = _save(w, root / 'x', mapping)
    assert rec['summary']['rows'] == 300 and len(rec['sources']) == 3 and len(rec['overlaps']) == 1

    # (L) 讀幾次：只數「整個檔內容」（folder_header 讀的前幾列不算）
    real = dw.read_table

    def counted(folder, pattern='*.csv'):
        full = {p.name: p.read_bytes() for p in folder.glob(pattern)}
        counts = {name: 0 for name in full}

        def wrapper(content, *a, **kw):
            for name, data in full.items():
                if content == data:
                    counts[name] += 1
            return real(content, *a, **kw)
        return counts, wrapper

    w, root = _box(tmp_path, monkeypatch, 'L1')
    _put(root / 'x', 'a.csv', base.iloc[:120])
    _put(root / 'x', 'b.csv', base.iloc[100:200])
    _put(root / 'x', 'c.csv', base.iloc[200:])
    counts, wrapper = counted(root / 'x')
    with monkeypatch.context() as m:
        m.setattr(dw, 'read_table', wrapper)
        _save(w, root / 'x', mapping)
    assert counts == {'a.csv': 3, 'b.csv': 3, 'c.csv': 2}
    w, root = _box(tmp_path, monkeypatch, 'L2')
    _put(root / 'x', 'short.csv', base.iloc[:60])
    _put(root / 'x', 'zlong.csv', base.iloc[:120])
    counts, wrapper = counted(root / 'x')
    with monkeypatch.context() as m:
        m.setattr(dw, 'read_table', wrapper)
        _save(w, root / 'x', mapping)
    assert counts == {'short.csv': 2, 'zlong.csv': 3}
    w, root = _box(tmp_path, monkeypatch, 'L3')
    _put(root / 'x', 'a.csv', base)
    (root / 'x' / 'b.csv').write_bytes((root / 'x' / 'a.csv').read_bytes())
    calls = []

    def bytes_same(content, *a, **kw):
        if content == (root / 'x' / 'a.csv').read_bytes():
            calls.append(1)
        return real(content, *a, **kw)
    with monkeypatch.context() as m:
        m.setattr(dw, 'read_table', bytes_same)
        _save(w, root / 'x', mapping)
    assert len(calls) == 3  # 第一輪兩次、第二輪不讀、第 6 步只解析一次
    w, root = _box(tmp_path, monkeypatch, 'L4')  # 兩台機台都重疊的一對檔：第二輪各讀 1 次，不是每台機台讀一次
    two = pd.concat([base.assign(機台='L1'), base.assign(機台='L2')], ignore_index=True)
    head, tail = two[two.index.isin(list(range(120)) + list(range(300, 420)))], two[two.index.isin(list(range(100, 300)) + list(range(400, 600)))]
    _put(root / 'x', 'a.csv', head)
    _put(root / 'x', 'b.csv', tail)
    counts, wrapper = counted(root / 'x')
    with monkeypatch.context() as m:
        m.setattr(dw, 'read_table', wrapper)
        rec = _save(w, root / 'x', mapping)
    assert counts == {'a.csv': 3, 'b.csv': 3} and len(rec['overlaps']) == 2

    # (M) na != nb：a 在交集有洞；rows 在身分裡，要是被拿掉那個檔的列數
    w, root = _box(tmp_path, monkeypatch, 'M')
    a, b = _put(root / 'x', 'a.csv', pd.concat([other.iloc[:100], other.iloc[120:]], ignore_index=True)), _put(root / 'x', 'b.csv', base.iloc[90:150])
    key = _problem('overlap_choice', _save, w, root / 'x', mapping).detail[0]['key']
    chose_b = _save(w, root / 'x', mapping, overlap_choices={key: _up(b)})
    assert chose_b['overlaps'][0]['rows'] == 40 and chose_b['summary']['rows'] == 300 and len(chose_b['sources']) == 2
    chose_a = _save(w, root / 'x', mapping, overlap_choices={key: _up(a)})
    assert chose_a['overlaps'][0]['rows'] == 60 and chose_a['summary']['rows'] == 280 and chose_a['sources'] == [_up(a)]

    # (N) 比對前要和 normalize_frame 看到同樣的東西（現在綠，守的是之後改壞：比對另外寫了一份取時間與機台的程式）
    w, root = _box(tmp_path, monkeypatch, 'N1')  # 欄順序不同又重疊：照欄名比，內容還是相同（不然明明一樣卻要人選）
    _put(root / 'x', 'a.csv', base.iloc[:120])
    _put(root / 'x', 'b.csv', base.iloc[100:][['時間', 'TEMP', 'FEED', 'PRES', '產品', '機台']])
    rec = _save(w, root / 'x', mapping)
    assert rec['overlaps'][0]['same'] is True and rec['summary']['rows'] == 300
    w, root = _box(tmp_path, monkeypatch, 'N2')  # 機台欄帶空白：正規化之後是同一台，沒去空白就看不到重疊，一路走到寫檔前才以「程式錯誤」擋下
    _put(root / 'x', 'a.csv', base.iloc[:120].assign(機台=' R-101 '))
    _put(root / 'x', 'b.csv', base.iloc[100:])
    assert _problem('overlap_choice', _save, w, root / 'x', mapping).detail[0]['key'].startswith('R-101|')
    w, root = _box(tmp_path, monkeypatch, 'N3')  # 固定機台名帶空白：紀錄要寫正規化之後的名字，overlaps 在身分裡
    _put(root / 'x', 'a.csv', base.iloc[:120])
    _put(root / 'x', 'b.csv', base.iloc[100:])
    rec = _save(w, root / 'x', spec(machine_column=None, machine=' R-101 '))
    assert [o['machine'] for o in rec['overlaps']] == ['R-101']


# ---------------- T-W1b-3 ----------------
def test_gaps_between_files_are_counted_and_never_filled(tmp_path, monkeypatch):
    """T-W1b-3 WHY：缺口要照實報、不補值（R-02 (a)）；逐檔加總 cadence_breaks 會漏掉檔與檔之間的空檔。既有測試沒有跨檔缺口。"""
    w, root = _box(tmp_path, monkeypatch)
    f = _frame()
    _put(root / 'x', 'a.csv', f.iloc[:100])
    _put(root / 'x', 'b.csv', f.iloc[150:])
    rec = _save(w, root / 'x', spec())
    frame = _process(w, rec)
    one = _whole(w, pd.concat([f.iloc[:100], f.iloc[150:]], ignore_index=True), spec())
    assert rec['summary']['rows'] == 250 and len(frame) == 250
    assert rec['summary']['cadence_breaks'] == 1 == one['summary']['cadence_breaks']
    assert frame['timestamp'].diff().max() == pd.Timedelta(minutes=51)


# ---------------- T-W1b-4 ----------------
def test_headers_must_name_the_same_columns_and_problems_say_how_to_fix(tmp_path, monkeypatch):
    """T-W1b-4 WHY：欄名不同的檔接在一起會把欄對錯（或根本是另一種表）；只差欄的順序時照欄名讀不會錯，擋下的話現場只能回 PI 重匯
    （轉檔工具不能重排欄）；訊息要依原因給做法，不然「移出、改檔名規則」幫不了要合併的另一期；N 個檔讀不出來時不能要人按 N 次保存；
    轉檔工具的 tag_list.csv 會和寬表放在一起；重疊偵測排到第 6 步之前以後，檔有問題時要先報問題，不能先問要選哪一份，也不能略過壞
    檔繼續比。既有 read_table 的表頭測試只管單一檔。"""
    f = _frame().assign(模式='steady')
    mapping = spec(mode_column='模式', mode=None)
    parts = [f.iloc[:100], f.iloc[100:200], f.iloc[200:]]

    def three(root, folder='x'):
        for i, part in enumerate(parts, 1):
            _put(root / folder, f'wide_{i}.csv', part)
        return root / folder

    # (A) 只差欄的順序：照存，資料檔和欄順序都相同的那一份逐位相同，身分不同
    w, root = _box(tmp_path, monkeypatch, 'A')
    rec_same = _save(w, three(root, 'same'), mapping)
    three(root, 'order')
    swapped = parts[1][['時間', 'TEMP', 'FEED', 'PRES', '產品', '機台', '模式']]
    _put(root / 'order', 'wide_2.csv', swapped)
    rec = _save(w, root / 'order', mapping)
    assert rec['header'] == list(f.columns) and rec['data_sha256'] == rec_same['data_sha256'] and rec['identity'] != rec_same['identity']

    # (B) 多一欄
    w, root = _box(tmp_path, monkeypatch, 'B')
    three(root)
    _put(root / 'x', 'wide_4.csv', parts[0].assign(Z=1))
    e = _problem('header', _save, w, root / 'x', mapping)
    assert 'wide_4.csv' in str(e) and '多了：Z' in str(e) and 'wide_1.csv' not in str(e)
    assert w.snapshots() == [] and _sealed(w, '.csv') == []
    # (B2) 少了「模式」欄
    w, root = _box(tmp_path, monkeypatch, 'B2')
    three(root)
    _put(root / 'x', 'wide_4.csv', parts[0].drop(columns='模式'))
    e = _problem('header', _save, w, root / 'x', mapping)
    assert '--mode-tag' in str(e) and '同一組 OPTS' in str(e)
    # (B3) 少了點位
    w, root = _box(tmp_path, monkeypatch, 'B3')
    three(root)
    _put(root / 'x', 'wide_4.csv', parts[0].drop(columns='TEMP'))
    e = _problem('header', _save, w, root / 'x', mapping)
    assert 'Tag not found' in str(e) and '--exclude' in str(e)
    # (B4) 多了 7 欄：只列 5 個＋「等 2 欄」
    w, root = _box(tmp_path, monkeypatch, 'B4')
    three(root)
    _put(root / 'x', 'wide_4.csv', parts[0].assign(**{f'Z{i}': 1 for i in range(7)}))
    e = _problem('header', _save, w, root / 'x', mapping)
    assert 'Z0、Z1、Z2、Z3、Z4等 2 欄' in str(e) or 'Z0、Z1、Z2、Z3、Z4 等 2 欄' in str(e)
    assert 'Z5' not in str(e)
    # (C) 參考取多數：一個叫 a.csv 的是少數，只點名它
    w, root = _box(tmp_path, monkeypatch, 'C')
    _put(root / 'x', 'a.csv', parts[0].drop(columns='PRES'))
    _put(root / 'x', 'b.csv', parts[1])
    _put(root / 'x', 'c.csv', parts[2])
    e = _problem('header', _save, w, root / 'x', mapping)
    assert 'a.csv' in str(e) and 'b.csv' not in str(e) and 'c.csv' not in str(e)
    # (C2) tag_list.csv 被挑到：「看起來不是同一種表」
    w, root = _box(tmp_path, monkeypatch, 'C2')
    three(root)
    _put(root / 'x', 'tag_list.csv', pd.DataFrame({'欄名': ['FEED'], '點位': ['L1-FIC'], '說明': ['x']}))
    e = _problem('header', _save, w, root / 'x', mapping)
    assert 'tag_list.csv' in str(e) and '看起來不是同一種表' in str(e)
    # (D) 兩個用 cp950 寫、表頭有中文的檔，編碼選 utf-8-sig：一句訊息點名兩個檔
    w, root = _box(tmp_path, monkeypatch, 'D')
    (root / 'x').mkdir()
    (root / 'x' / 'p.csv').write_bytes(parts[0].to_csv(index=False).encode('cp950'))
    (root / 'x' / 'q.csv').write_bytes(parts[1].to_csv(index=False).encode('cp950'))
    e = _problem('read', _save, w, root / 'x', mapping)
    assert 'p.csv' in str(e) and 'q.csv' in str(e) and '編碼' in str(e)
    assert w.snapshots() == [] and _sealed(w, '.csv') == []
    # (E) 預設規則挑不到 tag_list.csv
    w, root = _box(tmp_path, monkeypatch, 'E')
    three(root)
    _put(root / 'x', 'tag_list.csv', pd.DataFrame({'欄名': ['FEED']}))
    rec = _save(w, root / 'x', mapping, pattern=dw.FOLDER_PATTERN)
    assert dw.FOLDER_PATTERN == 'wide_*.csv' and len(rec['sources']) == 3 and 'tag_list.csv' not in w.source_names(rec)
    # (F) 第一輪出錯的路：檔有問題時先報問題，不是先問要選哪一份
    w, root = _box(tmp_path, monkeypatch, 'F')
    bad_time = f.iloc[:120].copy()
    bad_time.iloc[3, bad_time.columns.get_loc('時間')] = '不是時間'
    bad_text = f.iloc[100:].astype({'TEMP': object}).assign(FEED=f.iloc[100:]['FEED'] + 1)
    bad_text.iloc[150, bad_text.columns.get_loc('TEMP')] = 'Bad Input'
    _put(root / 'x', 'a.csv', bad_time)
    _put(root / 'x', 'b.csv', bad_text)
    e = _problem('read', _save, w, root / 'x', mapping)
    assert 'a.csv' in str(e) and 'b.csv' in str(e) and '還沒選' not in str(e)
    w, root = _box(tmp_path, monkeypatch, 'F1')  # 一個檔時間壞掉、另兩個檔內容不同地重疊：不能略過壞檔繼續比（會先問要選哪一份）
    _put(root / 'x', 'a.csv', bad_time)
    _put(root / 'x', 'b.csv', f.iloc[120:200])
    _put(root / 'x', 'c.csv', f.iloc[180:].assign(FEED=f.iloc[180:]['FEED'] + 1))
    e = _problem('read', _save, w, root / 'x', mapping)
    assert 'a.csv' in str(e) and '第 5 列' in str(e) and '還沒選' not in str(e)
    w, root = _box(tmp_path, monkeypatch, 'F2')  # 機台欄有空白、內容又不同：寫真正的問題（含列號），不問要選哪一份
    blank_a, blank_b = f.iloc[:120].copy(), f.iloc[100:].assign(FEED=f.iloc[100:]['FEED'] + 1)
    blank_a.iloc[5, blank_a.columns.get_loc('機台')] = ''
    blank_b.iloc[5, blank_b.columns.get_loc('機台')] = ''
    _put(root / 'x', 'a.csv', blank_a)
    _put(root / 'x', 'b.csv', blank_b)
    e = _problem('read', _save, w, root / 'x', mapping)
    assert '空白' in str(e) and '第 7 列' in str(e) and '還沒選' not in str(e)
    # (G) 表頭讀不出來要在第 5 步擋（現在綠，守的是之後改壞：不擋的話讀得出來的檔已經先封存了）；這一句是表頭、編碼、分隔符要改，改了就得重新列出
    w, root = _box(tmp_path, monkeypatch, 'G')
    _put(root / 'x', 'good.csv', parts[0])
    (root / 'x' / 'bad.csv').write_bytes(b'A,A\n1,2\n')
    e = _problem('read', _save, w, root / 'x', mapping)
    assert 'bad.csv' in str(e) and '欄位名稱' in str(e) and '重新按「列出檔案並讀取欄位」' in str(e) and _sealed(w, '.csv') == []
    # (H) 每個檔都錯在同一句，但錯的是檔本身（讀表時第 3 列欄數不對）：不是表單沒填完，要點名每個檔（V1 必修 1 的另一面）
    w, root = _box(tmp_path, monkeypatch, 'H')
    (root / 'x').mkdir()
    for name, part in (('p.csv', parts[0]), ('q.csv', parts[1])):
        lines = part.to_csv(index=False).splitlines()
        lines[2] += ',多一格'
        (root / 'x' / name).write_text('\n'.join(lines) + '\n', encoding='utf-8-sig')
    e = _problem('read', _save, w, root / 'x', mapping)
    assert '這幾個檔讀不出來' in str(e) and 'p.csv' in str(e) and 'q.csv' in str(e) and str(e).count('欄數與表頭不一致') == 2
    # (H2) 兩個檔錯在同一句、第三個檔沒問題：表單錯的話每個檔都會錯，所以是那兩個檔的問題，要點名
    w, root = _box(tmp_path, monkeypatch, 'H2')
    for name, part in (('p.csv', parts[0]), ('q.csv', parts[1])):
        typed = part.astype({'TEMP': object})
        typed.iloc[5, typed.columns.get_loc('TEMP')] = 'Bad Input'
        _put(root / 'x', name, typed)
    _put(root / 'x', 'r.csv', parts[2])
    e = _problem('read', _save, w, root / 'x', mapping)
    assert '這幾個檔讀不出來' in str(e) and 'p.csv' in str(e) and 'q.csv' in str(e) and 'r.csv' not in str(e)
    # (H3) 每個檔都卡在同一列、同一個字（放兩份時也會這樣）：句子寫了列號就是檔本身的事，不能說成「設定要改」（「請修正原檔」接在後面會自相矛盾），
    # 兩條路都寫、列出檔名，不然找不到要改哪個檔
    how = '改的是上面的設定就直接再按一次保存；改的是檔案本身，要重新按「列出檔案並讀取欄位」'
    (root / 'x' / 'r.csv').unlink()  # 原檔列：p、q 都還是第 5 筆那一格 Bad Input
    e = _problem('read', _save, w, root / 'x', mapping)
    assert '設定要改' not in str(e) and 'p.csv' in str(e) and 'q.csv' in str(e) and str(e).count('含非數值') == 1 and how in str(e)
    w, root = _box(tmp_path, monkeypatch, 'H3')  # 第 N 列：兩個檔同一列時間空白
    for name, part in (('p.csv', parts[0]), ('q.csv', parts[1])):
        blank = part.copy()
        blank.iloc[5, blank.columns.get_loc('時間')] = ''
        _put(root / 'x', name, blank)
    e = _problem('read', _save, w, root / 'x', mapping)
    assert '設定要改' not in str(e) and 'p.csv' in str(e) and 'q.csv' in str(e) and str(e).count('第 7 列的時間是空白') == 1 and how in str(e)


# ---------------- T-W1b-5 ----------------
def test_lab_detection_and_confirmations_follow_each_file(tmp_path, monkeypatch):
    """T-W1b-5 WHY：只有某一個檔是 PI 平均或保持值時，全部合起來算會被其他檔稀釋（W1 審查 A S-4；本例 60／100 的檔合起來只剩
    66／300＝22%）；擋下的句子要寫是哪個檔，人才找得到要重匯的那一份；量測極限的確認不能因為分檔就漏掉。既有 T-W1-4 只管單檔。"""
    w, root = _box(tmp_path, monkeypatch, 'lab')
    cells = {i: f'{90 + i / 7:.3f}' for i in (10, 40, 80)}
    cells.update({100 + i: f'{90 + i / 7:.3f}' for i in range(60)})
    cells.update({210: '91.5', 240: '92.5', 280: '93.5'})
    f = _frame(300, Y1=cells)
    _put(root / 'x', 'first.csv', f.iloc[:100])
    _put(root / 'x', 'second.csv', f.iloc[100:200])
    _put(root / 'x', 'third.csv', f.iloc[200:])
    mapping = spec(lab={'Y1': _decl()})
    with pytest.raises(dw.LabConfirmationRequired) as caught:
        _save(w, root / 'x', mapping)
    text = str(caught.value)
    assert caught.value.columns == ['Y1'] and 'second.csv' in text and '60／100' in text
    assert 'first.csv' not in text and 'third.csv' not in text and dw.LAB_CONFIRM_LABEL in text
    rec = _save(w, root / 'x', mapping, lab_confirmed=True)
    lab = rec['summary']['lab']['Y1']
    assert lab['suspect'] == ['dense'] and lab['by_machine']['R-101']['rows'] == 300 and lab['by_machine']['R-101']['valid'] == 66
    assert rec['lab_confirmation'] == {'confirmed': True, 'columns': ['Y1']}

    w, root = _box(tmp_path, monkeypatch, 'range')
    values = fx3_clean()
    ramp = 59 + 0.05 * np.arange(100)  # 第 3 個檔：每列 +0.05，第 21 筆起超過上限 60（從範圍內逐步越過，像真實偏移）
    ramp[40:] = 59 + 0.05 * (np.arange(60) % 10)  # 之後回到範圍內
    values[200:, 1] = ramp
    f = fx3_frame(values)
    _put(root / 'x', 'a.csv', f.iloc[:100])
    _put(root / 'x', 'b.csv', f.iloc[100:200])
    _put(root / 'x', 'c.csv', f.iloc[200:])
    mapping = spec(valid_ranges={'TEMP': [None, 60]})
    with pytest.raises(dw.RangeConfirmationRequired) as range_caught:
        _save(w, root / 'x', mapping)
    assert 'TEMP' in str(range_caught.value)
    rec = _save(w, root / 'x', mapping, range_confirmed=True)
    assert rec['range_confirmation'] == {'confirmed': True, 'columns': ['TEMP']}


# ---------------- T-W1b-6 ----------------
def test_identity_ignores_folder_names_and_order_and_one_file_equals_upload(tmp_path, monkeypatch):
    """T-W1b-6 WHY：版本以身分互相引用：同一組資料因為資料夾或檔名不同變成兩個版本，模型與驗證紀錄就對不起來；單一檔走資料夾和
    上傳要是同一份。同一個工作區存第二次 INSERT OR IGNORE 只會拿回第一筆，看不出兩條路算出的摘要有沒有不同（摘要不在身分裡）；只有
    時間不遞增的檔，「一個檔也排序」才會改到位元組。既有 test_reimport_identity… 只有單一上傳。"""
    w, root = _box(tmp_path, monkeypatch)
    f = _frame()
    for name, part in (('a.csv', f.iloc[:100]), ('b.csv', f.iloc[100:200]), ('c.csv', f.iloc[200:])):
        _put(root / 'x', name, part)
    r1 = _save(w, root / 'x', spec())
    frozen = json.dumps(r1, sort_keys=True, ensure_ascii=False)
    for name, part in (('z3.csv', f.iloc[:100]), ('z1.csv', f.iloc[100:200]), ('z2.csv', f.iloc[200:])):
        _put(root / 'other' / 'sub', name, part)
    r2 = _save(w, root / 'other' / 'sub', spec())
    assert r2['id'] == r1['id'] and r2['identity'] == r1['identity'] and len(w.snapshots()) == 1
    units = dict(UNITS, FEED='kg/h')
    r3 = _save(w, root / 'x', spec(units=units))
    assert r3['id'] != r1['id']
    _put(root / 'x', 'd.csv', _frame().assign(時間=pd.date_range('2026-09-02 08:00', periods=300, freq='min').strftime('%Y-%m-%d %H:%M:%S')))
    r4 = _save(w, root / 'x', spec())
    assert r4['id'] != r1['id'] and json.dumps(w._get('snapshots', r1['id']), sort_keys=True, ensure_ascii=False) == frozen

    # 一個檔＝上傳：區塊排列（L1 整段、再 L2 整段；整份的時間不是遞增），兩個工作區各存一次
    base = _frame(100)
    block = pd.concat([base.assign(機台='L1'), base.assign(機台='L2')], ignore_index=True)
    w1, root1 = _box(tmp_path, monkeypatch, 'one_folder')
    _put(root1 / 'x', 'block.csv', block)
    by_folder = _save(w1, root1 / 'x', spec(), title='同一個標題')
    w2 = dw.DataWorkspace(tmp_path / 'one_upload' / 'hi_data' / 'workspace')
    by_upload = w2.create_snapshot(w2.upload('block.csv', (root1 / 'x' / 'block.csv').read_bytes())['id'], spec(), title='同一個標題')
    keys = set(by_folder) | set(by_upload)
    for key in keys - {'id', 'created_at'}:
        assert by_folder.get(key) == by_upload.get(key), key
    assert by_folder['data_sha256'] == by_upload['data_sha256'] and isinstance(by_folder['sources'], list) and len(by_folder['sources']) == 1
    assert _process(w1, by_folder)['machine_id'].tolist() == ['L1'] * 100 + ['L2'] * 100  # 列序＝原檔順序（沒有被排序）


# ---------------- T-W1b-7 ----------------
def _junction(link, target):
    import _winapi
    _winapi.CreateJunction(str(target), str(link))


@pytest.mark.skipif(os.name != 'nt', reason='junction 只有 Windows 有')
def test_folder_import_reads_only_inside_the_configured_root(tmp_path, monkeypatch):
    """T-W1b-7 WHY：網頁程式讀得到這台電腦的檔：只讀指定的匯入資料夾，啟動檔的 HOST 被改掉時，別台電腦也叫不到其他資料夾的檔（Q1）；
    字串開頭比對會放過 import2 這種相鄰資料夾；junction 一般帳號就建得了，不解開連結就跑得出去（symlink 那段在沒有開發人員模式的
    電腦會略過，不能只靠它）；使用者選了 Q1 (b)：沒設也要讀得到、建好不用重開；data_dir() 可能是相對路徑、hi_data 可能是連結，算錯就
    讀到別的資料夾，畫面寫的和後端讀的也會不同；根目錄落在工作區裡，PI 匯出檔會進每一份備份；改環境變數才要重開 start_ui.cmd，只關
    分頁的人會卡住。既有測試沒有比對檔名規則那一句；根目錄是新的。"""
    from frontend import data_workspace as view
    from health_index.deploy import ingest
    ws = tmp_path / 'hi_data' / 'workspace'
    anchor = Path(tmp_path.anchor)

    # 沒設：預設是工作區往上兩層的 pi；程式不建、不快取
    monkeypatch.delenv('HEALTH_INDEX_IMPORT_ROOT', raising=False)
    assert dw.import_root_path(ws) == (tmp_path / 'pi', True)
    e = _problem('root', dw.import_root, ws)
    for piece in ('請先建這個資料夾', str(tmp_path / 'pi'), 'mkdir "', '不用重開'):
        assert piece in str(e), piece
    assert '視窗' not in str(e) and not (tmp_path / 'pi').exists()
    (tmp_path / 'pi').mkdir()
    assert dw.import_root(ws) == tmp_path / 'pi'
    (tmp_path / 'pi2' / 'x').mkdir(parents=True)
    (tmp_path / 'other').mkdir()
    root = tmp_path / 'pi'
    assert '不在裡面' in str(_problem('folder', dw.resolve_import_folder, str(tmp_path / 'pi2' / 'x'), root))
    assert '..' in str(_problem('folder', dw.resolve_import_folder, str(root) + '\\..\\other', root))

    # 相對路徑（data_dir() 可能回相對路徑）
    (tmp_path / 'app').mkdir()
    monkeypatch.chdir(tmp_path / 'app')
    assert dw.import_root_path('..\\hi_data\\workspace') == (tmp_path / 'pi', True)
    assert dw.import_root_path('workspace') == (tmp_path / 'pi', True)
    monkeypatch.chdir(tmp_path)

    # 靠近磁碟根目錄（只算路徑、不建）；落在工作區裡面擋（不得 DataWorkspace(anchor/pi)，那樣會真的建出來）
    assert dw.import_root_path(anchor / 'x' / 'workspace') == (anchor / 'pi', True)
    assert dw.import_root_path(anchor / 'workspace') == (anchor / 'pi', True)
    for inside in (anchor, anchor / 'pi'):
        _problem('root', dw.import_root_path, inside)
        text, warn = view.folder_root_text(inside)
        assert warn is True and '資料工作區' in text
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', str(ws))
    _problem('root', dw.import_root_path, ws)
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', str(ws / 'sub'))
    _problem('root', dw.import_root_path, ws)
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', str(tmp_path))
    assert dw.import_root_path(ws) == (tmp_path, False)

    # 有設
    given = tmp_path / 'given'
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', str(given))
    assert dw.import_root_path(ws) == (given, False)
    e = _problem('root', dw.import_root, ws)
    for piece in ('請先建這個資料夾', '不用重開', 'start_ui.cmd', '視窗'):
        assert piece in str(e), piece
    for blank in ('', '   ', '""'):
        monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', blank)
        assert dw.import_root_path(ws) == (tmp_path / 'pi', True), repr(blank)
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', 'relative\\pi')
    e = _problem('root', dw.import_root_path, ws)
    assert '完整路徑' in str(e) and '視窗' in str(e) and '請先建' not in str(e)
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', f'  "{given}"  ')  # 頭尾空白與成對雙引號（start_ui.cmd 常見寫法）
    assert dw.import_root_path(ws) == (given, False)
    assert dw.import_root_path(ws, environ={}) == (tmp_path / 'pi', True)  # environ 給了就只看它

    # hi_data 是 junction：往上推不解開連結，畫面寫的和後端讀的要同一個；目標放不同深度才分得出 abspath、resolve、self.root
    monkeypatch.delenv('HEALTH_INDEX_IMPORT_ROOT', raising=False)
    box = tmp_path / 'j'
    box.mkdir()
    far = box / 'far' / 'away' / 'big'
    far.mkdir(parents=True)
    link = box / 'hi_data'
    _junction(link, far)
    try:
        linked = link / 'workspace'
        assert dw.import_root_path(linked) == (box / 'pi', True)
        text, warn = view.folder_root_text(linked)
        assert str(box / 'pi') in text and warn is True
        store = dw.DataWorkspace(linked)
        e1 = _problem('root', store.create_folder_snapshot, 'x', '*.csv', spec(), expect=[])
        e2 = _problem('root', store.folder_overlaps, 'x', '*.csv', spec(), expect=[])
        for e in (e1, e2):
            assert str(box / 'pi') in str(e) and 'far\\away' not in str(e)
    finally:
        os.rmdir(link)

    # 用這個實例的工作區，不另讀環境變數
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(tmp_path / 'elsewhere' / 'deep' / 'workspace'))
    assert dw.import_root_path(ws) == (tmp_path / 'pi', True)
    store = dw.DataWorkspace(ws)
    _put(root / 'L1', 'wide_1.csv', _frame(10))
    rec = store.create_folder_snapshot(str(root / 'L1'), 'wide_*.csv', spec(), expect=_expect(root / 'L1'))
    assert rec['summary']['rows'] == 10

    # 有設的其餘情況：名稱前綴相同、..、相對路徑、同一組壞規則（和自動監控的檔案資料來源同一句）
    w, root = _box(tmp_path, monkeypatch, 'set')
    (root.parent / 'import2' / 'x').mkdir(parents=True)
    (root.parent / 'outside').mkdir()
    (root / 'L1').mkdir()
    assert '不在裡面' in str(_problem('folder', dw.resolve_import_folder, str(root.parent / 'import2' / 'x'), root))
    assert '..' in str(_problem('folder', dw.resolve_import_folder, str(root) + '\\..\\outside', root))
    assert '..' in str(_problem('folder', dw.resolve_import_folder, str(root) + '/../outside', root))
    assert dw.resolve_import_folder('L1', root) == root / 'L1'
    assert dw.resolve_import_folder(f'"{root / "L1"}"', root) == root / 'L1'
    _problem('folder', dw.resolve_import_folder, '   ', root)
    _problem('folder', dw.resolve_import_folder, str(root / 'missing'), root)
    (root / 'afile').write_bytes(b'x')
    assert '不是資料夾' in str(_problem('folder', dw.resolve_import_folder, str(root / 'afile'), root))
    for pattern in ('', '   ', 'x/*.csv', 'x\\*.csv', '..*.csv'):
        e = _problem('pattern', w.create_folder_snapshot, str(root / 'L1'), pattern, spec(), expect=[])
        assert str(e) == dw.FILE_PATTERN_RULE, pattern
        with pytest.raises(ingest.SourceError) as caught:
            ingest._check_file_connection({'folder': 'x', 'pattern': pattern})
        assert str(caught.value) == dw.FILE_PATTERN_RULE and caught.value.code == 'config', pattern
    assert dw.check_file_pattern('  wide_*.csv ') == 'wide_*.csv'

    # junction 跑出根目錄：解開後不在裡面（一般帳號就建得了，不會被略過）
    outside = root.parent / 'outside'
    _put(outside, 'wide_1.csv', _frame(10))
    trap = root / 'j'
    _junction(trap, outside)
    try:
        e = _problem('folder', w.create_folder_snapshot, str(trap), '*.csv', spec(), expect=_expect(outside))
        assert '不在裡面' in str(e)
    finally:
        os.rmdir(trap)

    # 目錄 symlink（只有建不了才略過這一小段：沒有開發人員模式的電腦建不了，junction 那段已經守住）
    sym = root / 's'
    try:
        os.symlink(str(outside), str(sym), target_is_directory=True)
    except OSError:
        sym = None
    if sym is not None:
        try:
            _problem('folder', w.create_folder_snapshot, str(sym), '*.csv', spec(), expect=_expect(outside))
        finally:
            os.rmdir(sym)
    # 資料夾裡一個指到外面的 CSV symlink → 不在清單裡
    file_sym = root / 'L1' / 'wide_out.csv'
    try:
        os.symlink(str(outside / 'wide_1.csv'), str(file_sym))
    except OSError:
        file_sym = None
    if file_sym is not None:
        try:
            _put(root / 'L1', 'wide_in.csv', _frame(5))
            assert [f['name'] for f in dw.list_import_files(root / 'L1', '*.csv', root)] == ['wide_in.csv']
        finally:
            os.unlink(file_sym)
    assert w.snapshots() == [] and _sealed(w, '.csv') == []


# ---------------- T-W1b-8 ----------------
def test_size_limits_block_before_anything_is_saved_and_follow_h7b(tmp_path, monkeypatch):
    """T-W1b-8 WHY：1 分鐘 2 年的資料讀進來要 2.8 GiB 以上，8 GB 的電腦會很慢或停住（現場當下可用約 1 GB）；擋下要在讀檔、封存之前，
    而且要寫出做得到的做法；門檻照使用者確認的 H7b 60%、比實體記憶體總量；上傳的 10 萬列上限不能套到資料夾匯入（否則 2 年放不進一份）；
    沒有前提斷言時兩項只差 2%，CSV 小數位數一多「只看讀檔」的錯就抓不到；讀檔項只用一種算法時，各有一種常見寫法會低估（17 位數：
    施工圖自己教人在 Excel 另存的 CSV；2～3 位整數），大單檔接近門檻時就會放行跑不動的量。T-H7b 系列管自動建議；這是匯入的估算。"""
    f = _frame()
    # (A) 列數上限：超過擋（訊息含做法），剛好等於不擋
    w, root = _box(tmp_path, monkeypatch, 'A')
    for i, part in enumerate((f.iloc[:100], f.iloc[100:200], f.iloc[200:])):
        _put(root / 'x', f'{i}.csv', part)
    with monkeypatch.context() as m:
        m.setattr(dw, 'FOLDER_MAX_ROWS', 250)
        e = _problem('too_big', _save, w, root / 'x', spec())
    for piece in ('300', '250', '--step 600', 'wide_2025*.csv'):
        assert piece in str(e), piece
    assert w.snapshots() == [] and _sealed(w, '.csv') == []
    with monkeypatch.context() as m:
        m.setattr(dw, 'FOLDER_MAX_ROWS', 300)
        assert _save(w, root / 'x', spec())['summary']['rows'] == 300

    # (B) 記憶體：剛好 60% 算得動；少選一個參數結果會變（估算用選的參數數）
    w, root = _box(tmp_path, monkeypatch, 'B')
    contents = []
    for i, part in enumerate((f.iloc[:100], f.iloc[100:200], f.iloc[200:])):
        contents.append(_put(root / 'x', f'{i}.csv', part, float_format='%.6g').read_bytes())
    read = max(dw.folder_read_bytes(dw.folder_rows(c, 1) * 6, len(c)) for c in contents)
    for k in (3, 2):  # 前提：讀回那一項較大（§2.6 V6），參數數才會改變結果
        assert dw.FOLDER_USE_FACTOR * dw.frame_bytes(300, k) > read + dw.frame_bytes(300, k), k
    est = dw.folder_estimate(300, 3, read)
    assert est == dw.FOLDER_USE_FACTOR * dw.frame_bytes(300, 3)  # 讀回那一項有算進去（只看讀檔的話，60% 就差很多）
    total = math.ceil(est * 100 / 60)
    with monkeypatch.context() as m:
        m.setattr(wsd, '_physical_memory_bytes', lambda: total)
        assert _save(w, root / 'x', spec())['summary']['rows'] == 300
    w, root2 = _box(tmp_path, monkeypatch, 'B2')
    for i, part in enumerate((f.iloc[:100], f.iloc[100:200], f.iloc[200:])):
        _put(root2 / 'x', f'{i}.csv', part, float_format='%.6g')
    with monkeypatch.context() as m:
        m.setattr(wsd, '_physical_memory_bytes', lambda: total - 1)
        e = _problem('too_big', _save, w, root2 / 'x', spec())
        for piece in ('估計要用約', '60%', '格'):
            assert piece in str(e), piece
        assert w.snapshots() == [] and _sealed(w, '.csv') == []
        two = spec(features=['FEED', 'TEMP'], units={'FEED': 't/h', 'TEMP': 'C'})
        assert _save(w, root2 / 'x', two)['summary']['rows'] == 300

    # (C) 上傳的 10 萬列上限不套用；超過 10 萬列的這一版只給品質建模
    w, root = _box(tmp_path, monkeypatch, 'C')
    n = 100050
    long = pd.DataFrame({'時間': pd.date_range('2026-01-01', periods=n, freq='min').strftime('%Y-%m-%d %H:%M:%S'),
                         'FEED': np.arange(n) % 97, '機台': 'R-101', '產品': 'A'})
    _put(root / 'x', 'wide.csv', long)
    rec = _save(w, root / 'x', spec(features=['FEED'], units={'FEED': 't/h'}))
    assert rec['summary']['rows'] == n and '超過 100,000 列，這一版只能用在品質建模' in dw.quality_only(rec)
    # 原因句：連續監控精靈的選項標籤外面還有一層括號（「這一版只能建品質模型（…）」），這裡內層不用括號（主代理解凍 §4.6 的字）。
    # 剛好 10 萬列還是可以進連續監控：那是上傳的上限，一個上傳存得下的檔不能被擋（現在綠，守的是之後改壞）
    assert dw.quality_only_case(rec) == f'有 {n:,} 列，超過 100,000 列'
    assert dw.quality_only_case(dict(sources=['u1', 'u2'], summary=dict(rows=105120))) == '由 2 個檔合併、有 105,120 列，超過 100,000 列'
    assert dw.quality_only_case(dict(sources=['u'], summary=dict(rows=dw.MAX_ROWS))) is None
    assert dw.quality_only_case(dict(sources=['u'], summary=dict(rows=dw.MAX_ROWS + 1))) == '有 100,001 列，超過 100,000 列'

    # (D) 讀檔項兩種算法取大
    assert dw.folder_read_bytes(600, 8448) == 20 * 8448
    small = pd.DataFrame({c: np.full(100, 12) for c in 'ABCDEF'}).to_csv(index=False).encode()
    cells = dw.folder_rows(small, 1) * 6
    assert dw.FOLDER_READ_BYTES_PER_CELL * cells > dw.FOLDER_READ_FACTOR * len(small)
    assert dw.folder_read_bytes(cells, len(small)) == dw.FOLDER_READ_BYTES_PER_CELL * cells


# ---------------- T-W1b-9 ----------------
def test_files_changed_after_listing_are_not_saved(tmp_path, monkeypatch):
    """T-W1b-9 WHY：使用者核對的是預覽看到的那幾個檔；保存時檔被換掉（例如轉檔工具還在寫），存下的就不是看過的資料；第 8 步算出來的
    範圍只對同一份位元組有效，第 6 步重讀時不核對，就會照舊範圍剪新內容。比照既有 validate_preview（上傳）；資料夾是新的。"""
    f = _frame()

    def three(tag):
        w, root = _box(tmp_path, monkeypatch, tag)
        for name, part in (('a.csv', f.iloc[:100]), ('b.csv', f.iloc[100:200]), ('c.csv', f.iloc[200:])):
            _put(root / 'x', name, part)
        return w, root / 'x', _expect(root / 'x')

    w, folder, expect = three('A')  # 多加一列
    with (folder / 'c.csv').open('ab') as out:
        out.write(b'2026-09-02 08:00:00,1,2,3,A,R-101\r\n')
    e = _problem('changed', w.create_folder_snapshot, str(folder), '*.csv', spec(), expect=expect)
    assert '改過：c.csv' in str(e) and w.snapshots() == []
    w, folder, expect = three('B')  # 多放一個檔
    _put(folder, 'd.csv', f.iloc[:10])
    e = _problem('changed', w.create_folder_snapshot, str(folder), '*.csv', spec(), expect=expect)
    assert '多了：d.csv' in str(e) and w.snapshots() == []
    w, folder, expect = three('C')  # 刪一個
    (folder / 'b.csv').unlink()
    e = _problem('changed', w.create_folder_snapshot, str(folder), '*.csv', spec(), expect=expect)
    assert '少了：b.csv' in str(e) and w.snapshots() == []
    w, folder, expect = three('D')  # 大小相同、內容改一個字元
    data = bytearray((folder / 'a.csv').read_bytes())
    data[-5] = ord('1') if data[-5] != ord('1') else ord('2')
    (folder / 'a.csv').write_bytes(bytes(data))
    e = _problem('changed', w.create_folder_snapshot, str(folder), '*.csv', spec(), expect=expect)
    assert '改過：a.csv' in str(e) and w.snapshots() == []

    # (E) 第 8 步算完、第 6 步重讀之前檔被改
    w, root = _box(tmp_path, monkeypatch, 'E')
    _put(root / 'x', 'a.csv', f.iloc[:120])
    b = _put(root / 'x', 'b.csv', f.iloc[100:])
    expect = _expect(root / 'x')
    real = dw.overlap_plan

    def plan_then_change(*args, **kw):
        result = real(*args, **kw)
        data = bytearray(b.read_bytes())
        data[-5] = ord('1') if data[-5] != ord('1') else ord('2')
        b.write_bytes(bytes(data))
        return result
    monkeypatch.setattr(dw, 'overlap_plan', plan_then_change)
    _problem('changed', w.create_folder_snapshot, str(root / 'x'), '*.csv', spec(), expect=expect)
    assert w.snapshots() == [] and _sealed(w, '.npz') == []


# ---------------- T-W1b-10 ----------------
def test_merged_or_long_versions_stay_in_quality_modeling(tmp_path, monkeypatch):
    """T-W1b-10 WHY：合併版本的原檔列號在各檔重複：連續監控的驗證視窗與套用線主因會默默取到別的檔的列（W1b §2.6 R2：60 列取到 360 列）；
    超過 10 萬列的產線頁要算很久。擋在入口、白話說明、寫按鈕原名；品質建模（精靈、驗證頁）照常能用。只寫「這份的選項都不是 disabled」，
    找不到選項時會空轉通過（Rule 9）。既有測試沒有覆蓋這一點。"""
    from frontend import batch_wizard
    from health_index.batch_avm import lab_source
    from health_index.deploy.candidate_workspace import CandidateWorkspace
    from health_index.deploy.replay_workspace import ReplayWorkspace
    w, root = _box(tmp_path, monkeypatch)
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(w.root))
    wsd.clear_cache()
    f = _frame(300, Y1={10: '91', 150: '92', 250: '93'})
    for name, part in (('a.csv', f.iloc[:100]), ('b.csv', f.iloc[100:200]), ('c.csv', f.iloc[200:])):
        _put(root / 'x', name, part)
    mapping = spec(lab={'Y1': _decl()})
    rec = _save(w, root / 'x', mapping)
    why = dw.quality_only(rec)
    assert dw.quality_only_case(rec) == '由 3 個檔合併'
    for piece in ('建品質模型（用化驗值）', '用已存模型驗證其他資料', '③ 用既有模型檢查'):
        assert piece in why, piece
    jobs = w.jobs()
    with pytest.raises(ValueError) as caught:
        w.evaluate(rec['id'], tmp_path / 'registry.json', tmp_path, 'old', {})
    assert str(caught.value) == why and w.jobs() == jobs
    replay = ReplayWorkspace(w.root)
    jobs = replay.jobs()
    with pytest.raises(ValueError) as caught:
        replay.validate(dict(confirmed=True, actor='a', note='n', snapshot_id=rec['id']), registry_path=tmp_path / 'registry.json',
                        models_dir=tmp_path)
    assert str(caught.value) == why and replay.jobs() == jobs
    candidate = CandidateWorkspace(w.root)
    # 面板選了合併版、還沒有報告：要寫原因，不能先查報告回「找不到保存資料」，聽起來像資料不見了（V2 建議修 3）
    with pytest.raises(ValueError) as caught:
        candidate.context(None, rec['id'])
    assert str(caught.value) == why

    def never(*_a, **_k):
        raise AssertionError('不得讀整份資料')
    monkeypatch.setattr(candidate, 'report', lambda _r: dict(snapshot=rec))
    monkeypatch.setattr(candidate, 'read_snapshot', never)
    with pytest.raises(ValueError) as caught:
        candidate.context('r', rec['id'])
    assert str(caught.value) == why
    mine = [o for o in wsd.options(w.root) if wsd.parse_name(o['value'])[0] == rec['id']]
    assert len(mine) == 1 and mine[0]['disabled'] is True and '這一版只能建品質模型（由 3 個檔合併）' in mine[0]['label']
    source = lab_source.lab_source(wsd.dataset_name(rec['id'], 1), 'Y1')
    assert len(source.samples) == 3 and len(source.frame) == 300
    picks = [o for o in batch_wizard.source_options() if str(o['value']).endswith(rec['id'])]
    assert len(picks) == 1 and not picks[0].get('disabled')

    single = _whole(w, f.iloc[:100], mapping)
    assert dw.quality_only_case(single) is None and dw.quality_only(single) is None
    assert all('disabled' not in o for o in wsd.options(w.root) if wsd.parse_name(o['value'])[0] == single['id'])
    with pytest.raises(Exception) as caught:
        w.evaluate(single['id'], tmp_path / 'registry.json', tmp_path, 'old', {})
    assert '只能用在品質建模' not in str(caught.value)
    wsd.clear_cache()


# ---------------- T-W1b-11 ----------------
def test_v2_writer_records_source_files_and_merge_is_checked_before_writing(tmp_path, monkeypatch):
    """T-W1b-11 WHY：多檔時每列要記得來自哪個檔（追溯、之後連續監控要用）；_v2_bytes 不知道 sources 有多長，值超出範圍也寫得進去，之後
    每一版程式讀它都會報錯、從備份還原也救不回來；三道核對要真的接在寫檔之前。既有 T-W1-6 只管 source_file 全 0；D1 單檔位元組由
    BASELINE 守，這裡不重複。"""
    mapping = dw.canonical_mapping({**spec(lab={'Y1': _decl()}), 'header_row': 1})
    raw = _frame(10, Y1={2: '91'})
    raw.attrs['source_rows'] = list(range(2, 12))
    out, _ = dw.normalize_frame(raw, mapping)
    lab, _ = dw.normalize_lab(raw, mapping, out)
    sf = [0] * 4 + [1] * 6
    data = dw._v2_bytes(out, FEATURES, lab, source_file=sf)
    with zipfile.ZipFile(io.BytesIO(data)) as z, z.open('process__source_file.npy') as fh:
        assert np.lib.format.read_array(io.BytesIO(fh.read()), allow_pickle=False).tolist() == sf
    rec = dict(schema_version=2, id='x', title='x', sources=['u1', 'u2'], mapping=mapping)
    assert len(dw.snapshot_tables(rec, data)[0]) == 10
    with pytest.raises(ValueError, match='指到紀錄裡沒有的來源檔'):
        dw.snapshot_tables(dict(rec, sources=['u1']), data)
    for bad in ([0] * 9, [-1] + [0] * 9, [0.5] * 10):
        with pytest.raises(ValueError, match='來源檔編號'):
            dw._v2_bytes(out, FEATURES, lab, source_file=bad)

    frame = out.copy()
    good = np.asarray(sf, dtype=np.int32)
    assert dw._merge_problem(frame, good, lab, 2) is None
    assert dw._merge_problem(frame, np.asarray([2] + sf[1:], dtype=np.int32), lab, 2)
    broken_lab = lab.copy()
    broken_lab['source_file'] = 2
    assert dw._merge_problem(frame, good, broken_lab, 2)
    twice = frame.copy()
    twice.loc[1, 'source_row'] = twice.loc[0, 'source_row']
    assert dw._merge_problem(twice, good, lab, 2)
    back = frame.copy()
    back.loc[5, 'timestamp'] = back.loc[2, 'timestamp']
    assert dw._merge_problem(back, good, lab, 2)

    w, root = _box(tmp_path, monkeypatch)
    f = _frame(20)
    _put(root / 'x', 'a.csv', f.iloc[:10])
    _put(root / 'x', 'b.csv', f.iloc[10:])
    monkeypatch.setattr(dw, '_merge_problem', lambda *a: '測試')
    with pytest.raises(ValueError) as caught:
        _save(w, root / 'x', spec())
    assert '程式錯誤' in str(caught.value) and '不用重轉' in str(caught.value)
    assert w.snapshots() == [] and _sealed(w, '.npz') == []


# ---------------- T-W1b-17 ----------------
def _summary_without_first_rows(summary):
    out = json.loads(json.dumps(summary))
    for d in (out.get('declared_invalid') or {}).values():
        d.pop('first_rows', None)
    return out


def test_overlap_handling_is_part_of_the_version_and_equals_cutting_the_rows_by_hand(tmp_path, monkeypatch):
    """T-W1b-17 WHY：選擇沒進身分，同一組檔換個選法會拿回舊的那一份（INSERT OR IGNORE），建模就建在使用者沒選的資料上；沒有重疊時身分
    若變了，「一個檔＝上傳」與所有既有的資料版本都對不上；自動合併如果不等於手動剪掉，就是系統另外發明了一套合併規則（摘要算兩次、代碼
    筆數變多、原檔列號指錯檔），而且 read_snapshot 看不出來（讀回的製程表沒有 source_file），所以要直接核成員；來源檔順序若用剪之前的
    時間，開頭相同時就看上傳 id 碰運氣；被剪的檔有兩台機台時，拿掉列沒篩機台，另一台機台同時間的列會默默少掉，寫檔前三道核對照過；
    resolutions 沒排序時只改檔名就變兩個資料版本（一台機台時這個排序沒有承重，所以要兩台機台才測得到）；檔案時間進了身分的話，只碰
    一下檔案就變兩個資料版本；判成「一列都不剩」時只看其中一台機台，另一台整台不見；先剪再正規化是 2.2 版才有的好處，改回先正規化
    沒有測試會紅的話，壞值只在被拿掉那段的檔又會存不下。既有測試沒有覆蓋這一點（重疊是 2.1 版才有的處理）。"""
    values = fx3_clean()
    values[[50, 110, 200], 0] = -9999  # FEED 的代碼：有一筆在交集（第 100～119 列）裡
    f = fx3_frame(values)
    y = [''] * 300
    for i, text in {10: '91', 105: '92', 115: '-9999', 250: '93'}.items():  # 化驗：有效與代碼各一筆在交集裡
        y[i] = text
    f['Y1'] = y
    mapping = spec(lab={'Y1': _decl()}, invalid_codes={'FEED': [-9999]})

    # (A) 身分：選擇進身分；同樣選再存拿回同一筆；檔案時間不進身分
    w, root = _box(tmp_path, monkeypatch, 'A')
    other = f.assign(TEMP=f['TEMP'] + 1)
    a, b = _put(root / 'x', 'a.csv', f.iloc[:120]), _put(root / 'x', 'b.csv', other.iloc[100:])
    key = _problem('overlap_choice', _save, w, root / 'x', mapping).detail[0]['key']
    chose_a = _save(w, root / 'x', mapping, overlap_choices={key: _up(a)})
    chose_b = _save(w, root / 'x', mapping, overlap_choices={key: _up(b)})
    assert len({chose_a['id'], chose_b['id']}) == 2 and chose_a['identity'] != chose_b['identity']
    assert chose_a['data_sha256'] != chose_b['data_sha256']
    assert _save(w, root / 'x', mapping, overlap_choices={key: _up(a)})['id'] == chose_a['id'] and len(w.snapshots()) == 2
    os.utime(a, (1_000_000_000, 1_000_000_000))
    assert _save(w, root / 'x', mapping, overlap_choices={key: _up(a)})['id'] == chose_a['id'] and len(w.snapshots()) == 2
    assert chose_a['identity'] == dw._digest(dw._json(dict(upload=chose_a['sources'], mapping=chose_a['mapping'], parse=chose_a['parse'],
                                                           data_digest=chose_a['data_sha256'], overlaps=chose_a['overlaps'])).encode())
    w, root = _box(tmp_path, monkeypatch, 'A2')
    _put(root / 'x', 'a.csv', f.iloc[:100])
    _put(root / 'x', 'b.csv', f.iloc[100:])
    plain = _save(w, root / 'x', mapping)
    assert 'overlaps' not in plain
    assert plain['identity'] == dw._digest(dw._json(dict(upload=plain['sources'], mapping=plain['mapping'], parse=plain['parse'],
                                                         data_digest=plain['data_sha256'])).encode())

    # (B) 自動合併＝手動剪掉（同一份資料，只差被剪那個檔的原檔列號）
    w, root = _box(tmp_path, monkeypatch, 'B')
    a, b = _put(root / 'x', 'a.csv', f.iloc[:120]), _put(root / 'x', 'b.csv', f.iloc[100:])
    auto = _save(w, root / 'x', mapping)
    _assert_points_back(w, auto)  # (D) 留下的每一列都指回原檔那一列
    w2, root2 = _box(tmp_path, monkeypatch, 'B2')
    _put(root2 / 'x', 'a.csv', f.iloc[:120])
    _put(root2 / 'x', 'b_cut.csv', f.iloc[120:])
    manual = _save(w2, root2 / 'x', mapping)
    pd.testing.assert_frame_equal(_no_row(_process(w, auto)), _no_row(_process(w2, manual)), check_exact=True)
    pd.testing.assert_frame_equal(_no_lab_key(_lab(w, auto)), _no_lab_key(_lab(w2, manual)), check_exact=True)
    assert _summary_without_first_rows(auto['summary']) == _summary_without_first_rows(manual['summary'])
    one, two = _members(w, auto), _members(w2, manual)
    assert list(one) == list(two)
    assert {n for n in one if one[n] != two[n]} == {'process__source_row.npy', 'lab__source_row.npy'}
    sf = _member(w, auto, 'process__source_file.npy')
    rows, rows2 = _member(w, auto, 'process__source_row.npy'), _member(w2, manual, 'process__source_row.npy')
    assert (rows[sf == 0] == rows2[sf == 0]).all() and (rows[sf == 1] == rows2[sf == 1] + 20).all()
    lab_sf = _member(w, auto, 'lab__source_file.npy')
    lab_rows, lab_rows2 = _member(w, auto, 'lab__source_row.npy'), _member(w2, manual, 'lab__source_row.npy')
    assert (lab_rows[lab_sf == 0] == lab_rows2[lab_sf == 0]).all() and (lab_rows[lab_sf == 1] == lab_rows2[lab_sf == 1] + 20).all()
    frame = _process(w, auto)
    assert frame['timestamp'].is_unique and len(frame) == 300  # 每台機台的時間沒有重複、交集外一列沒少

    # (C) 內容不同時選 b ＝ 手動把 a 的最後 20 列剪掉再合併（剪的是尾巴，原檔列號不必挪）
    w, root = _box(tmp_path, monkeypatch, 'C')
    a, b = _put(root / 'x', 'a.csv', f.iloc[:120]), _put(root / 'x', 'b.csv', other.iloc[100:])
    key = _problem('overlap_choice', _save, w, root / 'x', mapping).detail[0]['key']
    chose_b = _save(w, root / 'x', mapping, overlap_choices={key: _up(b)})
    _assert_points_back(w, chose_b)
    w2, root2 = _box(tmp_path, monkeypatch, 'C2')
    _put(root2 / 'x', 'a_cut.csv', f.iloc[:100])
    _put(root2 / 'x', 'b.csv', other.iloc[100:])
    assert _save(w2, root2 / 'x', mapping)['data_sha256'] == chose_b['data_sha256']

    # (E) 開頭相同、短的是長的前段：資料檔和「只匯入長的那一個」逐位相同，身分不同
    w, root = _box(tmp_path, monkeypatch, 'E')
    _put(root / 'x', 'long.csv', f.iloc[:120])
    _put(root / 'x', 'short.csv', f.iloc[:60])
    both = _save(w, root / 'x', mapping)
    w2, root2 = _box(tmp_path, monkeypatch, 'E2')
    _put(root2 / 'x', 'long.csv', f.iloc[:120])
    alone = _save(w2, root2 / 'x', mapping)
    assert both['data_sha256'] == alone['data_sha256'] and both['identity'] != alone['identity']
    assert len(both['sources']) == 1  # 一列都不剩的檔不進 sources

    # (F) 來源檔順序用留下的列：長檔的頭被拿掉後要排第 2（上傳 id 安排成「用剪之前的時間」一定排錯）
    for shift in range(1, 200):
        changed = f.assign(TEMP=f['TEMP'] + shift)
        w, root = _box(tmp_path, monkeypatch, f'F{shift}')
        longer, shorter = _put(root / 'x', 'long.csv', f.iloc[:120]), _put(root / 'x', 'short.csv', changed.iloc[:60])
        if _up(longer) < _up(shorter):
            break
    assert _up(longer) < _up(shorter)
    key = _problem('overlap_choice', _save, w, root / 'x', mapping).detail[0]['key']
    rec = _save(w, root / 'x', mapping, overlap_choices={key: _up(shorter)})
    assert rec['sources'] == [_up(shorter), _up(longer)]
    w2, root2 = _box(tmp_path, monkeypatch, 'F_hand')
    _put(root2 / 'x', 'long_cut.csv', f.iloc[60:120])
    _put(root2 / 'x', 'short.csv', changed.iloc[:60])
    hand = _save(w2, root2 / 'x', mapping)
    assert (_member(w, rec, 'process__source_file.npy') == _member(w2, hand, 'process__source_file.npy')).all()

    # (G) 兩台機台
    plain_f = _frame()
    l1, l2 = plain_f.assign(機台='L1'), plain_f.assign(機台='L2')
    no_lab = spec()
    # 第一組：只有 L1 重疊；被剪的檔還有 L2，同時間的列不能少
    w, root = _box(tmp_path, monkeypatch, 'G1')
    _put(root / 'x', 'x.csv', pd.concat([l1.iloc[100:], l2], ignore_index=True))
    _put(root / 'x', 'y.csv', l1.iloc[:120])
    rec = _save(w, root / 'x', no_lab)
    frame = _process(w, rec)
    assert (frame.machine_id == 'L1').sum() == 300 and (frame.machine_id == 'L2').sum() == 300
    assert len(rec['overlaps']) == 1 and rec['overlaps'][0]['machine'] == 'L1' and rec['overlaps'][0]['rows'] == 20
    assert frame[frame.machine_id == 'L1']['timestamp'].is_unique
    _assert_points_back(w, rec)
    # 第二組：兩台都有重疊；改檔名讓機台出現的先後對調、清單倒序，拿回同一筆
    w, root = _box(tmp_path, monkeypatch, 'G2')
    pieces = (('a1.csv', 'z2.csv', l1.iloc[:120]), ('a2.csv', 'z1.csv', l1.iloc[100:]),
              ('b1.csv', 'c2.csv', l2.iloc[:120]), ('b2.csv', 'c1.csv', l2.iloc[100:]))
    for old, new, part in pieces:
        _put(root / 'x', old, part)
        _put(root / 'y', new, part)
    first = _save(w, root / 'x', no_lab)
    again = w.create_folder_snapshot(str(root / 'y'), '*.csv', no_lab, expect=_expect(root / 'y')[::-1])
    assert again['id'] == first['id'] and len(w.snapshots()) == 1 and len(first['overlaps']) == 2
    # 第三組：只有一台被整段蓋住，另一台還在，不算一列都不剩
    w, root = _box(tmp_path, monkeypatch, 'G3')
    _put(root / 'x', 'x.csv', pd.concat([l1.iloc[100:120], l2], ignore_index=True))
    _put(root / 'x', 'y.csv', l1)
    rec = _save(w, root / 'x', no_lab)
    frame = _process(w, rec)
    assert (frame.machine_id == 'L1').sum() == 300 and (frame.machine_id == 'L2').sum() == 300 and len(rec['sources']) == 2

    # (H) 壞值只在被拿掉的那段：選 X 存得下（等於手動剪掉）；選 Y 才擋，寫原檔列號
    w, root = _box(tmp_path, monkeypatch, 'H')
    bad = plain_f.astype({'TEMP': object})
    bad.iloc[110, bad.columns.get_loc('TEMP')] = 'Bad Input'
    x, y = _put(root / 'x', 'x.csv', plain_f.iloc[:120]), _put(root / 'x', 'y.csv', bad.iloc[100:])
    key = _problem('overlap_choice', _save, w, root / 'x', no_lab).detail[0]['key']
    chose_x = _save(w, root / 'x', no_lab, overlap_choices={key: _up(x)})
    e = _problem('read', _save, w, root / 'x', no_lab, overlap_choices={key: _up(y)})
    assert 'y.csv' in str(e) and '[12]' in str(e) and 'Bad Input' in str(e)  # 原檔第 12 列（第 110 列在這個檔是第 11 筆資料，表頭第 1 列）
    w2, root2 = _box(tmp_path, monkeypatch, 'H2')
    _put(root2 / 'x', 'x.csv', plain_f.iloc[:120])
    _put(root2 / 'x', 'y_cut.csv', plain_f.iloc[120:])
    pd.testing.assert_frame_equal(_no_row(_process(w, chose_x)), _no_row(_process(w2, _save(w2, root2 / 'x', no_lab))), check_exact=True)
