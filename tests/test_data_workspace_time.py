"""P0-11：時間與時區（使用者裁決 2026-10-07 第四步 Q6、(6)(7)）。

WHY：時區名稱打錯或選到 Etc/GMT+8 這類「合法但意思相反」的名稱時，以前要嘛跳出英文內部錯誤，要嘛默默保存成
差 1～16 小時的時間（之後所有比對都錯）。時間欄的錯誤以前沒有列號，十萬列的檔案根本找不到是哪一列。
"""
import io

import pandas as pd
import pytest

import health_index.deploy.data_workspace as dw
from health_index.deploy.data_workspace import DataWorkspace, clock_preview, normalize_frame, zone_trap


def frame(n=12, times=None):
    return pd.DataFrame({'time': times if times is not None else pd.date_range('2026-01-01', periods=n, freq='min').astype(str),
                         'pressure': [float(i) for i in range(n)], 'temp': [i / 3 for i in range(n)],
                         'product': ['A'] * n, 'machine': ['M1'] * n})


def mapping(**changes):
    return {**dict(timestamp='time', features=['pressure', 'temp'], timezone='Asia/Taipei',
                   machine_column='machine', product_column='product', machine='M1', product='A',
                   mode_column=None, campaign_column=None, mode='steady', y_column=None,
                   units={'pressure': 'bar', 'temp': 'C'}, sample_seconds=60), **changes}


ENGLISH = ('timestamp must be', 'day is out of range', 'UnknownTimeZoneError', 'invalid literal', 'Cannot infer',
           'mixed naive', 'NonExistentTimeError', 'AmbiguousTimeError', 'is not a valid', 'Unknown')


def _plain(text):
    return not any(e in text for e in ENGLISH)


@pytest.mark.parametrize('zone, words', [
    ('Etc/GMT+8', ['UTC−8', 'Asia/Taipei', '相反']),
    ('etc/gmt-8', ['UTC+8', '相反']),
    ('GMT+0', ['GMT+0']),
    ('EST', ['EST', '不含日光節約', 'America/New_York']),
    ('CST6CDT', ['CST6CDT', '美國中部', '不是台灣']),
    ('Factory', ['不是真實時區']),
])
def test_zone_traps_are_rejected_for_naive_times(zone, words):
    """WHY：這些名稱在時區資料庫裡合法，換算卻會默默差 1 到 16 小時；遇到沒寫時差的時間一律拒收並講清楚。"""
    with pytest.raises(ValueError) as exc:
        normalize_frame(frame(), mapping(timezone=zone))
    text = str(exc.value)
    assert all(w in text for w in words), text
    assert _plain(text)
    assert zone_trap(zone) is not None and zone_trap('Asia/Taipei') is None


# 在 b01db3a（本步驟改動前）實際保存的是 v1 值（asia/taipei 與 ROC 的資料檔都是 eaf4ab30…、US/Eastern 是 729f2cfd…）。
# 期望值改變（D1，W1 §7）：資料檔改成 schema 2 後，用 D1 實作的 create_snapshot 實際保存的值，寫死。
OLD = {'asia/taipei': ('39bcd6c4d3e68e703c825faf1881df39cdcd1c06a65fbc95f4a650dfdbe2fb8a',
                       '775d5e6c21da3a1cd6a038932931704575a4f81ea8389eba9701f41ce99deb52'),
       'ROC': ('de0e6b544557f906cadb4513ab8501fe88ac150f1bd2d2fbc1eded7cfae07f08',
               '775d5e6c21da3a1cd6a038932931704575a4f81ea8389eba9701f41ce99deb52'),
       'US/Eastern': ('75fc5a8c8ae22f0521bc9df75a8af9d6087981e9036fde78cff80f5ee2f71ba6',
                      '1e467b78c9add9b0531691244cab80082cd153ad00b9d58c458de7879fc0c8c2')}
FIRST_UTC = {'asia/taipei': '2025-12-31T16:00:00+00:00', 'ROC': '2025-12-31T16:00:00+00:00',
             'US/Eastern': '2026-01-01T05:00:00+00:00'}


@pytest.mark.parametrize('zone', sorted(OLD))
def test_zone_names_accepted_before_still_accepted(tmp_path, zone):
    """WHY：既有流程用同一組設定重新匯入時，不能突然被拒，身分與換算結果也不能改變（舊別名雖從選單移除，後端仍接受）。

    期望值改變（D1）：格式換了，身分重新釘住；『舊別名照收、換算結果不變』改由兩個別名的資料檔相同、和讀回的 UTC 時間
    來鎖，不靠 v1 位元組。"""
    w = DataWorkspace(tmp_path)
    upload = w.upload('data.csv', frame().to_csv(index=False).encode())['id']
    rec = w.create_snapshot(upload, mapping(timezone=zone), title='January')
    assert (rec['identity'], rec['data_sha256']) == OLD[zone]
    taipei = w.create_snapshot(upload, mapping(timezone='Asia/Taipei'), title='January')['data_sha256']
    assert (rec['data_sha256'] == taipei) is (zone != 'US/Eastern')  # 台北的兩個別名換算相同，US/Eastern 不同
    assert w.read_snapshot(rec['id'])[1]['timestamp'].iloc[0].isoformat() == FIRST_UTC[zone]


@pytest.mark.parametrize('zone', ['UTC+8', 'Taipei', 'GMT+8', '', '台北'])
def test_unknown_zone_message_is_plain(zone):
    with pytest.raises(ValueError) as exc:
        normalize_frame(frame(), mapping(timezone=zone))
    text = str(exc.value)
    assert _plain(text) and ('時區' in text)
    if zone:
        assert f'「{zone}」' in text or 'GMT+8' in text
    if zone in ('UTC+8', 'GMT+8'):
        assert '固定 UTC+08:00（不含日光節約）' in text and 'Asia/Taipei' in text


def test_fixed_offset_option_is_intuitive_and_converts_correctly(tmp_path):
    """WHY（使用者裁決 Q6）：海外有日光節約的廠若 DCS 全年用標準時間，需要固定時差選項；顯示與保存都用「UTC+08:00」
    這種直覺寫法（不沿用 Etc/GMT-8 相反的正負號），換算要正確。"""
    taipei, _ = normalize_frame(frame(), mapping())
    fixed, summary = normalize_frame(frame(), mapping(timezone='UTC+08:00'))
    assert fixed['timestamp'].tolist() == taipei['timestamp'].tolist()
    july = frame(times=pd.date_range('2026-07-01 08:00', periods=12, freq='min').astype(str))
    est, _ = normalize_frame(july, mapping(timezone='UTC-05:00'))
    ny, _ = normalize_frame(july, mapping(timezone='America/New_York'))
    assert est['timestamp'].iloc[0].isoformat() == '2026-07-01T13:00:00+00:00'
    assert ny['timestamp'].iloc[0].isoformat() == '2026-07-01T12:00:00+00:00'
    w = DataWorkspace(tmp_path)
    rec = w.create_snapshot(w.upload('data.csv', frame().to_csv(index=False).encode())['id'], mapping(timezone='UTC+08:00'))
    assert rec['mapping']['timezone'] == 'UTC+08:00' and rec['summary']['start'] == '2025-12-31T16:00:00+00:00'
    for bad in ('UTC+8:00', 'UTC+15:00', 'UTC+08:61'):
        with pytest.raises(ValueError, match='時區'):
            normalize_frame(frame(), mapping(timezone=bad))


def test_aware_strings_and_excel_native_times_unchanged(tmp_path):
    """WHY：既有正確行為不能變：時間已寫時差時直接採用（選任何時區都一樣，含陷阱名稱）；Excel 原生日期照舊換算。

    期望值改變（D1）：格式換了，資料檔摘要重新釘住；Excel 原生日期的換算結果改由讀回的時間直接鎖。"""
    f = frame(); f['time'] = [t + '+08:00' for t in f['time']]
    for zone in ('Asia/Taipei', 'Etc/GMT+8', 'UTC', ''):
        data, summary = normalize_frame(f, mapping(timezone=zone))
        assert summary['start'] == '2025-12-31T16:00:00+00:00'
    x = frame(); x['time'] = pd.date_range('2026-01-01 08:00', periods=12, freq='min')
    buf = io.BytesIO(); x.to_excel(buf, index=False, sheet_name='Data', engine='openpyxl')
    w = DataWorkspace(tmp_path)
    rec = w.create_snapshot(w.upload('data.xlsx', buf.getvalue())['id'], mapping(), sheet='Data')
    # xlsx 檔頭含建立時間，所以只比對資料檔雜湊。b01db3a 的 v1 值是 6a2e0e5c…；D1 實作後實際保存的 v2 值，寫死
    assert rec['data_sha256'] == 'd440f76302ef8950e3b6b314c432461133f4abe64179c41872ef63d3cd5a1d57'
    assert rec['summary']['start'] == '2026-01-01T00:00:00+00:00'
    assert w.read_snapshot(rec['id'])[1]['timestamp'].iloc[0].isoformat() == '2026-01-01T00:00:00+00:00'


def _xlsx(times, header_row):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = 'D'
    if header_row == 2:
        ws.append(['報表標題'])
    ws.append(['time', 'pressure', 'temp', 'product', 'machine'])
    for i, t in enumerate(times):
        ws.append([t, float(i), i / 3, 'A', 'M1'])
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()


CASES = {
    'blank': (lambda t: t[:4] + [None] + t[5:], 4, '是空白'),
    'invalid_date': (lambda t: t[:4] + ['2026-02-30 08:00:00'] + t[5:], 4, '不是存在的日期或時刻'),
    'slash': (lambda t: t[:4] + ['2026/01/01 00:04'] + t[5:], 4, '格式無法確認'),
    'duplicate': (lambda t: t[:4] + [t[3]] + t[5:], 4, '重複'),
    'reverse': (lambda t: t[:3] + [t[4], t[3]] + t[5:], 4, '早'),
    'mixed': (lambda t: t[:4] + [t[4] + '+08:00'] + t[5:], 4, '混用'),
}


@pytest.mark.parametrize('suffix', ['csv', 'xlsx'])
@pytest.mark.parametrize('kind', sorted(CASES))
def test_time_errors_name_the_source_row(tmp_path, kind, suffix):
    """WHY：十萬列的檔案沒有列號就找不到錯誤；訊息要白話中文、指出原檔第幾列（CSV、XLSX 表頭在第 2 列都要對）。"""
    change, index, words = CASES[kind]
    times = change(pd.date_range('2026-01-01', periods=8, freq='min').strftime('%Y-%m-%d %H:%M:%S').tolist())
    w = DataWorkspace(tmp_path)
    if suffix == 'csv':
        f = frame(8, times)
        u = w.upload('t.csv', f.to_csv(index=False).encode()); options = {}
        row = index + 2  # 表頭第 1 列，資料從第 2 列開始
    else:
        u = w.upload('t.xlsx', _xlsx(times, 2)); options = dict(sheet='D', header_row=2)
        row = index + 3  # 第 1 列標題、第 2 列表頭，資料從第 3 列開始
    with pytest.raises(ValueError) as exc:
        w.create_snapshot(u['id'], mapping(), **options)
    text = str(exc.value)
    assert f'第 {row} 列' in text and words in text, text
    assert _plain(text)


def test_order_rule_still_comes_from_time_index(monkeypatch):
    """WHY：列號只是說明；「同機台時間由早到晚、不重複」的判定仍由 preprocess.temporal.time_index 決定，不另立一套。"""
    real = dw.time_index

    def strict(values, *, name, ordered=False):
        if ordered:
            raise ValueError('timestamp: timestamp must be non-null, unique and increasing')
        return real(values, name=name)
    monkeypatch.setattr(dw, 'time_index', strict)
    with pytest.raises(ValueError, match='時間'):
        normalize_frame(frame(), mapping())


@pytest.mark.parametrize('when', ['2026-03-08 02:00:00', '2026-11-01 01:30:00'])
def test_dst_gap_and_overlap_name_row_and_reason(when):
    times = pd.date_range('2026-01-01', periods=6, freq='min').strftime('%Y-%m-%d %H:%M:%S').tolist()
    times[3] = when
    f = frame(6, times)
    with pytest.raises(ValueError) as exc:
        normalize_frame(f, mapping(timezone='America/New_York', sample_seconds=60))
    text = str(exc.value)
    assert '第 5 列' in text and '日光節約' in text and _plain(text), text


def test_clock_preview_matches_saved_conversion_and_shows_taipei():
    """WHY：核對表必須讓人一眼看出「檔案其實是 UTC」這個最常見的錯誤：台灣時間欄和原始時間差 8 小時；
    UTC 欄要等於真正保存的值；跨日光節約要提醒。"""
    f = frame(300, pd.date_range('2026-09-01 08:00', periods=300, freq='min').strftime('%Y-%m-%d %H:%M:%S'))
    rows = list(range(2, 302))
    _, summary = normalize_frame(f, mapping())
    preview = clock_preview(f['time'], rows, 'Asia/Taipei')
    assert preview['rows'][0]['row'] == 2 and preview['rows'][-1]['row'] == 301 and len(preview['rows']) == 6
    assert pd.Timestamp(preview['rows'][0]['utc']) == pd.Timestamp(summary['start'])
    assert pd.Timestamp(preview['rows'][-1]['utc']) == pd.Timestamp(summary['end'])
    assert preview['rows'][0]['taipei'].startswith('2026-09-01 08:00')
    assert preview['rows'][0]['local'].startswith('2026-09-01 08:00') and preview['aware'] is False
    as_utc = clock_preview(f['time'], rows, 'UTC')
    assert as_utc['rows'][0]['taipei'].startswith('2026-09-01 16:00')
    assert '改選 UTC' in as_utc['assumption'] or 'UTC' in as_utc['assumption']
    assert '第 2 列' in preview['assumption'] and 'Asia/Taipei' in preview['assumption']
    ny = frame(300, pd.date_range('2026-03-01', periods=300, freq='h').strftime('%Y-%m-%d %H:%M:%S'))
    ny.loc[[i for i in range(len(ny)) if ny['time'][i].startswith('2026-03-08 02')], 'time'] = '2026-03-08 03:30:00'
    dst = clock_preview(ny['time'], rows, 'America/New_York')
    assert '2026-03-08' in dst['dst_changes']
    fixed = clock_preview(f['time'], rows, 'UTC+08:00')
    assert fixed['rows'][0]['utc'] == preview['rows'][0]['utc'] and fixed['dst_changes'] == []
    with pytest.raises(ValueError, match='Etc/GMT\\+8'):
        clock_preview(f['time'], rows, 'Etc/GMT+8')


def test_clock_preview_for_aware_times_says_zone_is_ignored():
    f = frame(); f['time'] = [t + '+08:00' for t in f['time']]
    preview = clock_preview(f['time'], list(range(2, 14)), 'UTC')
    assert preview['aware'] is True and '直接採用' in preview['assumption']
    assert preview['rows'][0]['taipei'].startswith('2026-01-01 00:00')
