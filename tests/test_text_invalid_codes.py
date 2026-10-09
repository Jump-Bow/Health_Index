"""文字型無效值代碼（使用者裁決 2026-10-08 Q-M3）WHY 測試（Rule 9）。

WHY：PI／DCS 斷線或通訊逾時時，匯出檔裡常寫的是文字（「Bad Input」「I/O Timeout」）而不是數字。使用者裁決：
- **手動匯入維持擋下**（第四步 Q4）並給原檔列號——但要讓人知道可以怎麼處理；
- **每個參數可以宣告文字型無效值代碼**，宣告過的文字和 -9999 一樣標成無效（不猜數值、不刪列）；
- 自動監控遇到沒宣告的文字只把那一格當無效（見 test_ingest_file 的 Q-M3 測試）。
這些測試在下列任一情況回來時必須失敗：宣告了文字代碼仍然擋下；沒宣告就默默收成無效值（匯入路徑）；把手誤的數字
（多一個字母）當成文字代碼收下；沒宣告文字代碼的既有資料版本身分改變。
"""
import numpy as np
import pytest

from health_index.deploy.data_workspace import DataWorkspace, canonical_mapping, normalize_frame, split_codes
from p011_fixtures import fx3_frame, spec


def _bad_input_frame():
    f = fx3_frame().astype({'PRES': object, 'TEMP': object})
    f.loc[40, 'PRES'] = 'Bad Input'
    f.loc[41, 'PRES'] = ' I/O Timeout '
    f.loc[42, 'TEMP'] = 'Bad Input'
    return f


def test_import_still_blocks_undeclared_text_and_says_how_to_declare_it():
    """WHY（Q4 維持、Q-M3）：手動匯入遇到沒宣告的文字仍擋下並給原檔列號；訊息要指出那段文字，並說明可以把它加進
    這個參數的無效值代碼（不然使用者只能去改原檔）。"""
    with pytest.raises(ValueError) as exc:
        normalize_frame(_bad_input_frame(), spec())
    text = str(exc.value)
    assert 'PRES 含非數值，請修正原檔列 [42, 43]' in text or 'TEMP 含非數值' in text, text
    assert '「Bad Input」' in text and '無效值代碼' in text


def test_declared_text_codes_mark_cells_invalid_and_are_counted():
    """WHY（Q-M3）：每個參數宣告的文字代碼和數字代碼一樣：該格標成無效（NaN）、計入命中筆數，其他格不動。"""
    codes = {'PRES': [-9999, 'Bad Input', 'I/O Timeout'], 'TEMP': ['Bad Input', 99999]}
    data, summary = normalize_frame(_bad_input_frame(), spec(invalid_codes=codes))
    assert np.isnan(data['PRES'].to_numpy()[[40, 41]]).all() and np.isnan(data['TEMP'].to_numpy()[42])
    d = summary['declared_invalid']['PRES']
    assert d['codes']['Bad Input'] == 1 and d['codes']['I/O Timeout'] == 1 and d['codes']['-9999'] == 5
    assert d['code'] == 7
    assert summary['declared_invalid']['TEMP']['codes'] == {'Bad Input': 1, '99999': 1}


def test_text_codes_only_cover_their_own_parameter():
    """WHY：無效值代碼逐參數各自一組（第四步 Q1）；PRES 宣告了 Bad Input，TEMP 沒宣告就照樣擋。"""
    with pytest.raises(ValueError, match='TEMP 含非數值'):
        normalize_frame(_bad_input_frame(), spec(invalid_codes={'PRES': ['Bad Input', 'I/O Timeout']}))


def test_split_codes_keeps_text_with_spaces_and_still_splits_numbers():
    """WHY：「Bad Input」中間有空白，不能被拆成兩個代碼；舊寫法「-9999 99999」（空白分開的數字）照舊拆開。"""
    assert split_codes('-9999、Bad Input，I/O Timeout') == ['-9999', 'Bad Input', 'I/O Timeout']
    assert split_codes('-9999 99999') == ['-9999', '99999']
    assert split_codes('−9999；壞值') == ['-9999', '壞值']


@pytest.mark.parametrize('typo', ['9999O', '-9999l', '1e'])
def test_number_typos_are_not_accepted_as_text_codes(typo):
    """WHY：多打一個字母的數字（9999O）若被當成文字代碼收下，真正的 -9999 就不會被標成無效、會被當真值評分；
    這種只有一個英文字母的寫法照舊擋下「不是數字」。"""
    with pytest.raises(ValueError, match='不是數字'):
        canonical_mapping(spec(invalid_codes={'PRES': [typo]}))


def test_mixed_number_and_text_in_one_item_is_rejected():
    """WHY：「-9999 Bad Input」沒用「、」分開，系統不能猜是一個文字還是兩個代碼。"""
    with pytest.raises(ValueError, match='「、」'):
        canonical_mapping(spec(invalid_codes={'PRES': ['-9999 Bad Input']}))


def test_snapshot_identity_unchanged_without_text_codes_and_stable_with_them(tmp_path):
    """WHY：沒宣告文字代碼的資料版本身分與改動前逐位元相同（數字照舊排序）；宣告文字代碼時順序固定（數字在前、文字
    在後），同一組宣告寫法不同也是同一份資料版本。"""
    assert canonical_mapping(spec(invalid_codes={'PRES': ['99999', -9999]}))['invalid_codes'] == \
        {'PRES': [-9999.0, 99999.0]}
    a = canonical_mapping(spec(invalid_codes={'PRES': ['I/O Timeout', -9999, 'Bad Input']}))
    b = canonical_mapping(spec(invalid_codes={'PRES': ['Bad Input', '-9999', ' I/O  Timeout ']}))
    assert a == b and a['invalid_codes']['PRES'] == [-9999.0, 'Bad Input', 'I/O Timeout']
    w = DataWorkspace(tmp_path / 'ws')
    u = w.upload('x.csv', _bad_input_frame().to_csv(index=False).encode())
    rec = w.create_snapshot(u['id'], spec(invalid_codes={'PRES': ['Bad Input', 'I/O Timeout'], 'TEMP': ['Bad Input']}))
    assert rec['summary']['declared_invalid']['PRES']['codes'] == {'Bad Input': 1, 'I/O Timeout': 1}


def test_import_page_shows_text_codes_and_parses_them_from_the_units_table():
    """WHY：保存與報告核對紀錄要照實寫出宣告了哪些文字代碼（不能因為不是數字就讓畫面出錯）；單位表一格可同時填數字與
    文字代碼，用「、」分開。"""
    from frontend import data_workspace as view
    assert view.declared_text(spec(invalid_codes={'PRES': [-9999.0, 'Bad Input']})) == '代碼 PRES：-9999、「Bad Input」'
    got = view.declaration_fields([dict(source='PRES', codes='-9999、Bad Input', low='', high='')])
    assert got == dict(invalid_codes={'PRES': ['-9999', 'Bad Input']})
