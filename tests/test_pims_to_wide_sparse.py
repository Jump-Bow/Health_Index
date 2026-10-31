"""T0（資料分析師品質建模流程第 2 項）：PI 轉檔工具 pims_to_wide.py 不再略過比格點稀疏的點位（化驗值）。

WHY 總述（Rule 9）：分析師流程的第一步是「每筆例行化驗（Y）綁前 24 小時製程資料（X）為一批」，哪幾欄是化驗值由使用者在
資料管理匯入時勾選（D1）。T0 之前，轉檔工具看到比 10 分鐘格點稀疏的點位（化驗值一天一筆）就整欄略過，轉出來的寬表裡沒有
Y1、Y2，匯入時根本沒得選。T0 讓工具把稀疏點位照原值放進「取樣時間所在的那一格」（g ≤ t < g+step，也就是區間起點那一列），
不平均、不補值；同一格多筆只放最早一筆，其餘寫進轉換報告。工具本身不判斷哪幾欄是化驗值。

這些測試在下列任一情況回來時必須失敗：稀疏點位又被略過、同一格被平均或留了最晚一筆、被四捨五入到最近一列（取樣之後的
製程資料會被算進那一批）、整點的取樣因為浮點誤差掉到前一列、PI 錯誤文字變成數值或占掉同一格稍後的有效化驗、多出來的化驗
沒列在報告裡、寬表的時間範圍被製程資料範圍外的化驗撐大（或範圍外的化驗被默默丟掉）、--start／--end 之外的化驗被算成撞格或
無法判讀、沒有任何製程點位（例如 --step 設太小）時沒有停下而默默轉出錯位的表、化驗值被拿來判斷停機、照稀疏規則放的點位
沒有提醒（兩筆之間的空白不是缺資料），或密集點位（製程參數）的輸出跟著變了。

工具不是套件：用 importlib 從 docs/ 底下的路徑載入、呼叫它的 main([...])；T0 之前的舊版（92b70e5）用 git show 取出到暫存區
執行比對。既有測試沒有任何一條測這支工具。畫面與說明用語寫「化驗值」（使用者 2026-10-31 裁決）。
"""
import csv
import importlib.util
import json
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from openpyxl import Workbook

import health_index.deploy.data_workspace as dw

ROOT = Path(__file__).resolve().parents[1]
TOOL_IN_REPO = 'docs/handoff/field_trial/2026-10-18_real_data/tools/pims_to_wide.py'
TOOL = ROOT / TOOL_IN_REPO
BEFORE_T0 = '92b70e5d02b49b8c1008b2e4d92c89461e4dab8b'  # T0 之前最後一個 commit（工具在這之前沒改過）
EPOCH = datetime(1899, 12, 30)  # Excel 1900 日期系統的序號 0
NO_GOOD = '[-11059] No Good Data For Calculation'
TIMING = re.compile(r'"(parse_seconds|seconds)": [0-9.]+')


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope='module')
def tool():
    return _load(TOOL, 'pims_to_wide_current')


def _old_tool(tmp_path):
    """T0 之前的工具（git show 取出，原樣寫到暫存區再載入）；取不到時跳過並寫原因（不是失敗：比對的對象不在）。"""
    try:
        got = subprocess.run(['git', 'show', f'{BEFORE_T0}:{TOOL_IN_REPO}'], cwd=str(ROOT), capture_output=True)
    except FileNotFoundError:
        pytest.skip(f'找不到 git，取不到 T0 之前的轉檔工具（{BEFORE_T0}）來比對')
    if got.returncode != 0:
        pytest.skip(f'git 取不到 T0 之前的轉檔工具（{BEFORE_T0}；淺層 clone 或不是 git 工作目錄？）：'
                    + got.stderr.decode('utf-8', 'replace').strip())
    path = tmp_path / 'before_t0' / 'pims_to_wide.py'
    path.parent.mkdir()
    path.write_bytes(got.stdout)
    return _load(path, 'pims_to_wide_before_t0')


def _t(text):
    return datetime.strptime(text, '%Y-%m-%d %H:%M:%S' if text.count(':') == 2 else '%Y-%m-%d %H:%M')


def _pair(desc, tag, samples, declared=None, tail=None):
    """整理版的一組點位：samples＝[(datetime, 數字或 PI 文字)]；declared＝第 2 列數值欄那格；tail＝最後一筆之後只在數值欄的字。"""
    return desc, tag, samples, declared, tail


def _every(start, count, minutes, value, offset_s=0):
    """從 start 起每 minutes 分鐘一筆（每筆再偏 offset_s 秒）；value(i) → 第 i 筆的值。"""
    base = _t(start)
    return [(base + timedelta(seconds=i * minutes * 60 + offset_s), value(i)) for i in range(count)]


def _xlsx(path, pairs):
    """PI DataLink「整理版」的最小夾具：每個點位一組（時間欄, 數值欄）；第 1 列描述（時間欄那格，數值欄空白）、第 2 列點位名稱、
    第 3 列起資料。時間寫 Excel 序號（1900 日期系統，openpyxl 寫 16 位有效數字），值寫數字或 PI 的錯誤文字。"""
    book = Workbook()
    sheet = book.active
    for j, (desc, tag, samples, declared, tail) in enumerate(pairs):
        tc, vc = 2 * j + 1, 2 * j + 2
        sheet.cell(row=1, column=tc, value=desc)
        sheet.cell(row=2, column=tc, value=tag)
        if declared is not None:
            sheet.cell(row=2, column=vc, value=declared)
        for i, (when, value) in enumerate(samples):
            sheet.cell(row=3 + i, column=tc, value=(when - EPOCH).total_seconds() / 86400)
            sheet.cell(row=3 + i, column=vc, value=value)
        if tail is not None:
            sheet.cell(row=3 + len(samples), column=vc, value=tail)
    book.save(path)


def _process(days):
    """兩個製程點位：10 分鐘一筆、剛好在格點上（PI 計算值的樣子）。"""
    return [_pair('進料流量', 'AB-FIC-101.PV', _every('2026-09-01 00:00', days * 144, 10, lambda i: 120 + (i * 37 % 101) / 10)),
            _pair('反應溫度', 'AB-TI-205.PV', _every('2026-09-01 00:00', days * 144, 10, lambda i: 50 + (i * 53 % 97) / 100))]


def _lab(desc, tag, samples):
    return _pair(desc, tag, [(_t(when), value) for when, value in samples])


class _Result:
    """轉檔輸出：寬表（全部分檔依序接起來）、tag_list.csv、conversion_report.json。"""

    def __init__(self, out):
        self.files = sorted(out.glob('wide_*.csv'))
        self.header, self.rows = None, {}
        for path in self.files:
            with open(path, encoding='utf-8-sig', newline='') as fo:
                reader = csv.reader(fo)
                self.header = next(reader)
                for row in reader:
                    self.rows[row[0]] = dict(zip(self.header, row))
        with open(out / 'tag_list.csv', encoding='utf-8-sig', newline='') as fo:
            self.tags = {}
            for row in csv.DictReader(fo):
                self.tags.setdefault(row['點位'], row)
        report = json.loads((out / 'conversion_report.json').read_text(encoding='utf-8'))
        self.series = {}
        for rec in report['series']:
            self.series.setdefault(rec['tag'], rec)

    def filled(self, column):
        """這一欄有值的列：{列的時間: 寬表裡的字}。"""
        return {t: row[column] for t, row in self.rows.items() if row[column] != ''}


def _convert(tool, tmp_path, labs, days=3, extra=()):
    """days 天的兩個製程點位（days=0：沒有製程點位）＋給定的化驗值點位 → 轉檔（extra＝其他參數）→ _Result。"""
    pairs = (_process(days) if days else []) + [_lab(*lab) for lab in labs]
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / 'pi_export.xlsx'
    _xlsx(src, pairs)
    out = tmp_path / 'converted'
    tool.main([str(src), '--out', str(out), *extra])
    return _Result(out)


# ---------------- T0-1 ----------------
def test_sparse_lab_value_goes_into_its_own_slot_unchanged_and_nowhere_else(tool, tmp_path, capsys):
    """T0-1 WHY：化驗值一天一筆，轉檔時被整欄略過，匯入時就沒有 Y1 可選（T0 存在的理由）。放進寬表的必須是量到的那個數字，
    而且只在取樣時間所在的那一列（04:03 取樣 → 04:00 那一列，代表 [04:00, 04:10)），其他列空白：被平均、內插或補值（例如保持
    上一筆）時，之後切批就會把同一筆化驗算成很多筆，或配到沒人量過的值。照這個規則放的點位，畫面與 tag_list 都要提醒「兩筆之間
    是空白，不是缺資料」；它若其實是製程點位（--step 設太小），匯入時當製程參數會變成大片缺值。既有測試沒有覆蓋這一點（轉檔工具
    沒有任何測試）。"""
    res = _convert(tool, tmp_path, [('化驗值 Y1', 'LAB-Y1', [('2026-09-01 04:03', 98.25), ('2026-09-02 04:03', 97.31),
                                                             ('2026-09-03 04:03', 96.5)])])
    assert 'LAB-Y1' in res.header, '化驗值欄沒有輸出到寬表'
    assert res.header[:3] == ['時間', 'AB-FIC-101.PV', 'AB-TI-205.PV'] and len(res.rows) == 3 * 144
    assert res.filled('LAB-Y1') == {'2026-09-01 04:00:00': '98.25', '2026-09-02 04:00:00': '97.31',
                                    '2026-09-03 04:00:00': '96.5'}  # 其他 429 列空白
    rec, row = res.series['LAB-Y1'], res.tags['LAB-Y1']
    assert rec['output'] is True and rec['collisions'] == 0 and rec['collision_samples'] == []
    for words in ('比格點稀疏（例如化驗值）', '照原值放進所在的格', '不平均', '不補值'):
        assert words in rec['method'] and words in row['對齊方式'], (words, row['對齊方式'])
    assert row['輸出'] == 'True' and row['無法判讀格數'] == '0'
    for words in ('兩筆之間是空白，不是缺資料', '--step 可能設得太小', '不要選它當製程參數'):
        assert words in row['備註'], row['備註']
    lines = [x for x in capsys.readouterr().out.splitlines() if '照稀疏規則' in x]
    assert len(lines) == 1, lines
    for words in ('LAB-Y1', '兩筆之間是空白，不是缺資料', '--step 可能設得太小', '不要選它們當製程參數'):
        assert words in lines[0], lines[0]


# ---------------- T0-2 ----------------
def test_two_samples_in_one_slot_keep_the_earliest_and_report_the_other(tool, tmp_path):
    """T0-2 WHY：同一個 10 分鐘格裡有兩筆化驗（例如懷疑有錯而重量）時，平均兩筆會得到一個沒人量過的值（設計 §4.2「轉檔工具撞格」、
    審查 A 複驗 A2-S-T0）；留最晚那筆會把例行那筆換成加測。只放最早那筆（主代理擇定），另一筆的時間與數值要寫進
    conversion_report.json、記撞格筆數，tag_list 的備註要寫得出來，分析師才知道有化驗沒放進寬表。既有測試沒有覆蓋這一點。"""
    res = _convert(tool, tmp_path, [('化驗值 Y1', 'LAB-Y1', [('2026-09-01 04:01', 96.75), ('2026-09-01 04:05', 99.0),
                                                             ('2026-09-02 04:03', 97.5)])])
    assert 'LAB-Y1' in res.header, '化驗值欄沒有輸出到寬表'
    assert res.filled('LAB-Y1') == {'2026-09-01 04:00:00': '96.75', '2026-09-02 04:00:00': '97.5'}  # 不是 97.875、不是 99
    rec = res.series['LAB-Y1']
    assert rec['collisions'] == 1
    assert rec['collision_samples'] == [{'slot': '2026-09-01 04:00:00', 'time': '2026-09-01 04:05:00', 'value': 99.0}]
    note = res.tags['LAB-Y1']['備註']
    assert '同一格有多筆' in note and '最早' in note and '1 筆' in note and 'conversion_report.json' in note, note


# ---------------- T0-3 ----------------
def test_sample_late_in_a_slot_stays_in_its_slot_and_on_the_hour_stays_on_the_hour(tool, tmp_path):
    """T0-3 WHY：寬表的一列代表 [g, g+10 分)；之後切批取「化驗之前的 24 小時」到化驗那一列為止、不含那一列（W3a T-W3a-9）。
    04:07 取樣若四捨五入放到 04:10 那一列，04:00 那一列（含 04:07～04:10 取樣之後的製程資料）就被算進這一批（W3a §12 第 4 點）。
    另外整點 04:00 取樣的 Excel 序號換成秒有不到 1 微秒的誤差（這個夾具讀回 03:59:59.999999），直接無條件捨去會掉到 03:50
    那一列，例行時刻就錯一格；報告的第一筆、最後一筆時間也要照毫秒捨入後的時間寫（不寫成 03:59:59）。既有測試沒有覆蓋這一點。"""
    res = _convert(tool, tmp_path, [('化驗值 Y1', 'LAB-Y1', [('2026-09-01 04:00:00', 98.0), ('2026-09-02 04:07', 97.5),
                                                             ('2026-09-03 04:09:59', 96.5)])])
    assert 'LAB-Y1' in res.header, '化驗值欄沒有輸出到寬表'
    assert res.filled('LAB-Y1') == {'2026-09-01 04:00:00': '98', '2026-09-02 04:00:00': '97.5',
                                    '2026-09-03 04:00:00': '96.5'}
    assert res.rows['2026-09-02 04:10:00']['LAB-Y1'] == '' and res.rows['2026-09-01 03:50:00']['LAB-Y1'] == ''
    rec = res.series['LAB-Y1']
    assert (rec['first'], rec['last']) == ('2026-09-01 04:00:00', '2026-09-03 04:09:59')


# ---------------- T0-4 ----------------
def _dense_pairs():
    """只有密集點位的整理版：同間隔在格點上（含 PI 錯誤文字、第 2 列筆數與實際不符、低於停機門檻的一段）、同間隔但早 3 秒
    （對到最近格點會進下一格，無條件捨去會進前一格）、每分鐘一筆偏 30 秒（比格點密：區間平均或內插，跟「格內最早一筆」不同；
    含錯誤文字與 Resize 截斷）、從整點 04:00 開始的同間隔點位（第一筆的 Excel 序號有浮點誤差，舊版報告的 first 寫成 03:59:59：
    密集點位不能跟著稀疏點位改成毫秒捨入）、同一點位放兩次（數值相同：只輸出第一份）。共 2 天。"""
    def feed(i):
        return 0.0 if 100 <= i <= 105 else NO_GOOD if i in (10, 11) else 120 + (i * 37 % 101) / 10

    def pressure(i):
        return '[-11057] Not Enough Values For Calculation' if 200 <= i <= 203 else 3 + (i * 29 % 89) / 1000
    feed_rows = _every('2026-09-01 00:00', 288, 10, feed)
    return [_pair('進料流量', 'AB-FIC-101.PV', feed_rows, declared=290),
            _pair('反應溫度', 'AB-TI-205.PV', _every('2026-09-01 00:00', 288, 10, lambda i: 50 + (i * 53 % 97) / 100,
                                                    offset_s=-3), declared='Number of Values:'),
            _pair('壓力', 'AB-PI-310.PV', _every('2026-09-01 00:00', 2880, 1, pressure, offset_s=30),
                  tail='Resize to show all values'),
            _pair('液位', 'AB-LI-420.PV', _every('2026-09-01 04:00', 144, 10, lambda i: 40 + i % 7)),
            _pair('進料流量（另一份）', 'AB-FIC-101.PV', feed_rows)]


def _outputs(out):
    """輸出資料夾的每個檔（位元組）。conversion_report.json 只換掉每次跑都不同的地方：耗時兩個數字、--out 的資料夾路徑。"""
    files = {}
    for path in sorted(out.iterdir()):
        data = path.read_bytes()
        if path.name == 'conversion_report.json':
            text = TIMING.sub(lambda m: f'"{m.group(1)}": 0', data.decode('utf-8'))
            data = text.replace(json.dumps(str(out), ensure_ascii=False), '"<--out>"').encode('utf-8')
        files[path.name] = data
    return files


def _without(data, columns):
    """寬表位元組拿掉指定欄（工具逐列以逗號接起來、不加引號）。"""
    lines = data.decode('utf-8').split('\r\n')
    head = lines[0].split(',')
    keep = [i for i, name in enumerate(head) if name not in columns]
    return '\r\n'.join(','.join(line.split(',')[i] for i in keep) if line else line for line in lines).encode('utf-8')


@pytest.mark.parametrize('extra', [(), ('--agg', 'interp', '--product', 'A', '--mode-tag', 'AB-FIC-101.PV', '--mode-below',
                                        '50', '--transition-hours', '1', '--max-rows', '200')],
                         ids=['mean', 'interp-product-mode-split'])
def test_dense_tags_convert_byte_identical_to_the_tool_before_t0(tool, tmp_path, extra, capsys):
    """T0-4 WHY：使用者已經用舊版轉好的製程參數建過模型；建模與之後監控、審查的資料必須同一種轉法（試用回報：取值方式不同時
    73 段有 72 段誤報）。T0 只能多出化驗值欄，不能讓任何密集點位（同間隔對到最近格點、比格點密的區間平均或內插）、模式欄、
    產品欄、切檔或報告的其他內容有一個位元不同，只有密集點位時畫面也不出現稀疏規則的提醒。舊版取自 T0 之前的 92b70e5（git
    show；取不到時跳過並寫原因），同一份輸入各跑一次；conversion_report.json 只有耗時與輸出資料夾路徑不比。另外混入化驗值
    點位（含製程資料時間範圍外的樣本：範圍只由密集點位決定）時，寬表拿掉化驗值欄後也要和舊版逐位元相同（現場的檔就是 60 個
    製程點位＋Y1、Y2 放在一起）。這是回歸護欄：在未改的工具上必然通過（新舊相同），牙齒由變異測試證明（「密集點位也改用新
    規則」每一支都要被抓到）。"""
    old = _old_tool(tmp_path)
    src = tmp_path / 'dense.xlsx'
    _xlsx(src, _dense_pairs())
    old.main([str(src), '--out', str(tmp_path / 'before_t0_out'), *extra])
    capsys.readouterr()  # 舊版的畫面輸出不看
    tool.main([str(src), '--out', str(tmp_path / 'after_out'), *extra])
    assert '照稀疏規則' not in capsys.readouterr().out  # 只有密集點位：不出現稀疏規則的提醒
    before, after = _outputs(tmp_path / 'before_t0_out'), _outputs(tmp_path / 'after_out')
    assert sorted(after) == sorted(before) and len([n for n in after if n.startswith('wide_')]) == (2 if extra else 1)
    for name in before:
        assert after[name] == before[name], name

    labs = [_lab('化驗值 Y1', 'LAB-Y1', [('2026-08-29 04:00:00', 96.5), ('2026-09-01 04:03', 98.25),
                                     ('2026-09-01 04:06', 97.0), ('2026-09-02 04:00:00', 97.31)]),
            _lab('化驗值 Y2', 'LAB-Y2', [('2026-09-01 04:02', NO_GOOD), ('2026-09-01 16:30', 1230.5),
                                     ('2026-09-02 04:05', 1228.25), ('2026-09-04 04:05', 1227.5)])]  # 頭尾各一筆在範圍外
    mixed = tmp_path / 'mixed.xlsx'
    _xlsx(mixed, _dense_pairs()[:2] + labs + _dense_pairs()[2:])
    old.main([str(mixed), '--out', str(tmp_path / 'mixed_before_t0'), *extra])
    tool.main([str(mixed), '--out', str(tmp_path / 'mixed_after'), *extra])
    before, after = _outputs(tmp_path / 'mixed_before_t0'), _outputs(tmp_path / 'mixed_after')
    wide = sorted(n for n in before if n.startswith('wide_'))
    assert sorted(n for n in after if n.startswith('wide_')) == wide
    for name in wide:
        assert _without(after[name], {'LAB-Y1', 'LAB-Y2'}) == before[name], name


# ---------------- T0-5 ----------------
def test_pi_error_text_on_a_sparse_tag_is_blank_counted_and_does_not_take_the_slot(tool, tmp_path):
    """T0-5 WHY：PI 對化驗點位會寫狀態文字（例如 Bad Input、[-11059] No Good Data For Calculation）。照轉檔工具原本的規則，文字＝
    無法判讀＝空白、逐點位計數：變成數字就是假的化驗；整份轉檔因此失敗也不行。文字也不算一筆化驗：同一格裡文字在前、有效值
    在後時，放的是有效值（不然例行那天的化驗會被一則系統狀態擠出寬表；這一點設計沒寫，實作者擇定）。既有測試沒有覆蓋這一點
    （稀疏點位以前整欄略過，文字只計數、不輸出）。"""
    res = _convert(tool, tmp_path, [('化驗值 Y2', 'LAB-Y2', [('2026-09-01 04:02', NO_GOOD), ('2026-09-02 04:04', 'Bad Input'),
                                                             ('2026-09-02 04:06', 1230.5), ('2026-09-03 04:03', 1228.25)])])
    assert 'LAB-Y2' in res.header, '化驗值欄沒有輸出到寬表'
    assert res.filled('LAB-Y2') == {'2026-09-02 04:00:00': '1230.5', '2026-09-03 04:00:00': '1228.25'}
    rec, row = res.series['LAB-Y2'], res.tags['LAB-Y2']
    assert rec['text_values'] == {NO_GOOD: 1, 'Bad Input': 1} and rec['blank_slots'] == 1  # 只有文字的那一格
    assert rec['collisions'] == 0 and rec['collision_samples'] == []  # 文字不算撞格
    assert row['PI文字值(錯誤)'] == f'{NO_GOOD}×1；Bad Input×1' and row['無法判讀格數'] == '1'


# ---------------- T0-6 ----------------
def test_converted_lab_column_reads_back_through_the_data_workspace_lab_table(tool, tmp_path):
    """T0-6 WHY：這是 T0 存在的理由——轉出來的檔要能在資料管理把化驗值欄宣告成化驗值（D1），讀回的化驗表每一筆的取樣時間＝所在
    格的起點（台灣時間換成 UTC）、數值和 PI 裡的一樣（在 --digits 位數內）；同一格多出來的那一筆不能變成第二筆化驗，同一天
    另外加測的那筆要在。
    與既有 test_data_workspace_lab.py 的差別：那些用手寫的寬表，沒有經過轉檔工具。"""
    res = _convert(tool, tmp_path, [('化驗值 Y1', 'LAB-Y1', [('2026-09-01 04:03', 98.25), ('2026-09-02 04:00:00', 97.31),
                                                             ('2026-09-02 14:22', 97.0), ('2026-09-03 04:01', 96.75),
                                                             ('2026-09-03 04:05', 99.0)])])
    assert 'LAB-Y1' in res.header, '化驗值欄沒有輸出到寬表'
    (wide,) = res.files
    w = dw.DataWorkspace(tmp_path / 'ws')
    u = w.upload(wide.name, wide.read_bytes())
    mapping = dict(timestamp='時間', features=['AB-FIC-101.PV', 'AB-TI-205.PV'], timezone='Asia/Taipei',
                   machine_column=None, product_column=None, machine='L1', product='A', mode_column=None,
                   campaign_column=None, mode='steady', y_column=None, units={'AB-FIC-101.PV': 't/h', 'AB-TI-205.PV': 'C'},
                   sample_seconds=600, lab={'LAB-Y1': dict(item='Y1', unit='%', invalid_codes='-9999、-99999、99999')})
    rec = w.create_snapshot(u['id'], mapping, title='T0 轉檔')
    lab = dw.read_lab(rec, (w.root / rec['data_path']).read_bytes())
    assert [t.isoformat() for t in lab['sample_time']] == [
        '2026-08-31T20:00:00+00:00', '2026-09-01T20:00:00+00:00', '2026-09-02T06:20:00+00:00', '2026-09-02T20:00:00+00:00']
    assert lab['value'].tolist() == [98.25, 97.31, 97.0, 96.75]  # 逐位相同；99.0 只在轉換報告
    assert lab['item'].tolist() == ['Y1'] * 4 and lab['status'].tolist() == ['valid'] * 4
    assert rec['summary']['lab']['Y1']['samples'] == 4 and 'lab_confirmation' not in rec  # 一天一筆，不會被當成 PI 平均值


# ---------------- T0-7 ----------------
def test_lab_samples_outside_the_process_range_stay_out_of_the_table_but_are_listed(tool, tmp_path):
    """T0-7 WHY：化驗值匯出的期間常比製程資料長。範圍外的化驗也放進寬表的話，會多出好幾個月製程欄全空白的列，匯入後變成一大段
    缺值；那些化驗也沒有製程時窗，組不成批。所以寬表的時間範圍照舊只由密集點位（製程資料）決定（主代理擇定，Rule 7），範圍外的
    化驗不放進寬表，但要逐筆（時間、數值）列進轉換報告、計筆數、tag_list 備註寫得出來——不能默默丟掉（Rule 12）。範圍外同一格的
    兩筆不算撞格，兩筆都列出；「無法判讀格數」「整段固定值」只算寬表裡的格（範圍外只有 PI 文字的那一格不算，PI 文字照舊計數）。
    沒有任何密集點位時（只匯出了化驗值，或 10 分鐘資料配 --step 300 讓每個點位都比格點稀疏）要停下、白話寫原因與改法（主代理
    擇定）：舊版遇到 --step 設太小會停，不能變成默默轉出錯位的表；只有化驗值的寬表在資料管理也配不到製程資料。既有測試沒有
    覆蓋這一點。"""
    lab = ('化驗值 Y1', 'LAB-Y1', [('2026-08-30 04:02', 97.0), ('2026-08-31 04:00', NO_GOOD), ('2026-09-01 04:03', 98.25),
                                  ('2026-09-02 04:03', 98.25), ('2026-09-05 04:01', 96.0),
                                  ('2026-09-05 04:04', 95.5)])  # 製程資料是 09-01 00:00～09-03 23:50
    dense_only = _convert(tool, tmp_path / 'dense_only', [])
    res = _convert(tool, tmp_path / 'with_lab', [lab])
    assert 'LAB-Y1' in res.header, '化驗值欄沒有輸出到寬表'
    assert list(res.rows) == list(dense_only.rows) and len(res.rows) == 3 * 144  # 範圍和只有製程資料時相同
    assert res.filled('LAB-Y1') == {'2026-09-01 04:00:00': '98.25', '2026-09-02 04:00:00': '98.25'}
    rec, row = res.series['LAB-Y1'], res.tags['LAB-Y1']
    assert rec['outside_range'] == 3 and rec['collisions'] == 0 and rec['collision_samples'] == []
    assert rec['outside_samples'] == [{'time': '2026-08-30 04:02:00', 'value': 97.0},
                                      {'time': '2026-09-05 04:01:00', 'value': 96.0},
                                      {'time': '2026-09-05 04:04:00', 'value': 95.5}]
    assert rec['text_values'] == {NO_GOOD: 1} and rec['blank_slots'] == 0 and rec['constant'] is True
    assert (row['無法判讀格數'], row['整段固定值']) == ('0', 'True')
    note = row['備註']
    assert '另有 3 筆在寬表的時間範圍之外' in note and 'conversion_report.json' in note and '同一格' not in note, note

    # 沒有任何密集點位：停下，不轉出只有化驗值或錯位的表。製程點位是被 --exclude 拿掉的（或重複而沒輸出）時，要列出那些點位、
    # 不給「--step 改大」的建議（step 沒設錯）；真的每個點位都比格點稀疏時才給
    hidden = '另有 2 個點位沒有輸出（同一點位重複，或 --include／--exclude）'
    for name, labs, days, extra, step, excluded in (
            ('lab_only', [lab], 0, (), '600', False), ('step300', [], 3, ('--step', '300'), '300', False),
            ('exclude', [lab], 3, ('--exclude', 'AB-FIC-101.PV,AB-TI-205.PV'), '600', True)):
        with pytest.raises(SystemExit) as e:
            _convert(tool, tmp_path / name, labs, days=days, extra=extra)
        text = str(e.value)
        assert f'都比 --step（{step} 秒）稀疏' in text and '沒有製程點位可以決定寬表的時間範圍' in text, (name, text)
        if excluded:
            assert hidden in text and "'AB-FIC-101.PV', 'AB-TI-205.PV'" in text and '--step 600 或更大' not in text, text
        else:
            assert '--step 600 或更大' in text and '和製程資料的檔一起轉' in text and '另有' not in text, (name, text)
        assert not list((tmp_path / name / 'converted').glob('wide_*.csv')), name


# ---------------- T0-8 ----------------
def test_start_and_end_narrow_the_table_before_lab_samples_are_placed(tool, tmp_path):
    """T0-8 WHY：--start／--end 是使用者要的寬表範圍。化驗照「寬表實際的範圍」放：範圍外的不放進寬表、逐筆列進報告（不然使用者
    以為轉進去了）；撞格、無法判讀格數、整段固定值只算寬表裡的格——寬表外的兩筆不能被報成「同一格多筆」，寬表外只有 PI 文字的格
    不能算成無法判讀（主代理擇定）。既有測試沒有覆蓋這一點。"""
    lab = ('化驗值 Y1', 'LAB-Y1', [('2026-09-01 04:01', 95.0), ('2026-09-01 04:05', 95.5), ('2026-09-01 12:00', NO_GOOD),
                                  ('2026-09-02 04:03', 98.25), ('2026-09-02 16:00', 98.25), ('2026-09-03 04:03', 97.0)])
    res = _convert(tool, tmp_path, [lab], extra=('--start', '2026-09-02 00:00', '--end', '2026-09-03 00:00'))
    assert 'LAB-Y1' in res.header, '化驗值欄沒有輸出到寬表'
    assert (list(res.rows)[0], list(res.rows)[-1], len(res.rows)) == ('2026-09-02 00:00:00', '2026-09-02 23:50:00', 144)
    assert res.filled('LAB-Y1') == {'2026-09-02 04:00:00': '98.25', '2026-09-02 16:00:00': '98.25'}
    rec, row = res.series['LAB-Y1'], res.tags['LAB-Y1']
    assert rec['outside_samples'] == [{'time': '2026-09-01 04:01:00', 'value': 95.0},
                                      {'time': '2026-09-01 04:05:00', 'value': 95.5},
                                      {'time': '2026-09-03 04:03:00', 'value': 97.0}]
    assert (rec['outside_range'], rec['collisions'], rec['blank_slots'], rec['constant']) == (3, 0, 0, True)
    assert rec['text_values'] == {NO_GOOD: 1}  # PI 文字照舊計數
    assert '另有 3 筆在寬表的時間範圍之外' in row['備註'] and '同一格' not in row['備註'], row['備註']


# ---------------- T0-9 ----------------
def test_a_sparse_tag_cannot_decide_the_shutdown_mode(tool, tmp_path):
    """T0-9 WHY：模式欄（停機、轉換）要靠連續的製程點位判斷。化驗值一天一筆，拿來判斷停機時兩筆之間全是「沿用前一筆」，整份資料
    的停機標記都是假的，之後切批、建模都跟著錯。舊版因為略過稀疏點位而停下；T0 讓稀疏點位進得了寬表之後，這個擋法要明確保留，
    並說清楚要改用製程點位（護欄）。既有測試沒有覆蓋這一點。"""
    with pytest.raises(SystemExit) as e:
        _convert(tool, tmp_path, [('化驗值 Y1', 'LAB-Y1', [('2026-09-01 04:03', 98.25), ('2026-09-02 04:03', 97.31),
                                                          ('2026-09-03 04:03', 96.5)])],
                 extra=('--mode-tag', 'LAB-Y1', '--mode-below', '50'))
    text = str(e.value)
    assert 'LAB-Y1' in text and '比格點稀疏（例如化驗值），不能用來判斷停機' in text and '請用製程點位' in text, text
    assert not list((tmp_path / 'converted').glob('wide_*.csv'))  # 停下就不產生寬表
