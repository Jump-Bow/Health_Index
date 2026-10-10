"""P0-3 WHY 測試：模型資料或事件檔不見／損壞時，每一個讀取它們的畫面都不得整頁錯誤或假裝是空系統。

只測一個 callback 時，其他頁拋錯仍會是綠燈（Rule 9），所以這裡對三種狀態 × 九個讀取點參數化。
fleet 與回播頁的 callback 是 register() 內的閉包，以假的 app 物件取出，指到本測試的暫存路徑。
"""
import json
import sys
from pathlib import Path

import pytest

from health_index.deploy import demo
from health_index.deploy.assets import AssetStore
from health_index.deploy.events import IncidentStore

TITLES = {'registry_corrupt': '模型資料檔損壞', 'registry_missing': '找不到原本的模型資料',
          'incidents_corrupt': '事件紀錄檔損壞'}


class _FakeApp:
    def __init__(self):
        self.fns = {}

    def callback(self, *args, **kwargs):
        def deco(fn):
            self.fns[fn.__name__] = fn
            return fn
        return deco

    def clientside_callback(self, *args, **kwargs):
        return None


def _setup(tmp_path, monkeypatch, state):
    from frontend import demo_app as ui
    models, data = tmp_path / 'models', tmp_path / 'workspace'
    store = AssetStore(str(models / 'registry.json'))
    p = store.create_process(display_name='Line A', dataset='synthetic')
    IncidentStore(str(models / 'incidents.json')).open_incident(product=p['id'], window=[0, 1], health=.2,
                                                                 confidence=.9, top_cause='x')
    monkeypatch.setattr(demo, '_score_current', lambda *a, **k: (None, None, 'data_unavailable'))
    demo.assets_overview(str(models / 'registry.json'), str(models), incidents_path=str(models / 'incidents.json'),
                         workspace_dir=str(data))
    if state == 'registry_corrupt':
        (models / 'registry.json').write_bytes((models / 'registry.json').read_bytes()[:25])
    elif state == 'registry_missing':
        (models / 'registry.json').unlink()
    else:
        (models / 'incidents.json').write_bytes((models / 'incidents.json').read_bytes()[:25])
    for name, value in [('_MODELS_DIR', models), ('_REGISTRY', models / 'registry.json'),
                        ('_INCIDENTS', models / 'incidents.json'), ('_DATA_DIR', data)]:
        monkeypatch.setattr(ui, name, str(value))
    return ui, models, data, p['id']


def _bytes(models):
    return {n: (models / n).read_bytes() for n in ('registry.json', 'incidents.json') if (models / n).exists()}


def _call(name, ui, models, data, pid, monkeypatch):
    from frontend import fleet, replay_workspace as rw
    reg, inc = str(models / 'registry.json'), str(models / 'incidents.json')
    if name == 'home':
        return ui._home_metrics('home', 0, 0, 0)
    if name == 'fleet':
        app = _FakeApp(); fleet.register(app, registry_path=reg, models_dir=str(models), incidents_path=inc, workspace_dir=str(data))
        return app.fns['_fleet_metrics']('fleet', None, 0, 0, 0)
    if name == 'line_detail':  # 經由真正的 _fleet_detail 閉包（它的 try 會降級顯示；設計 §3.6「不變」）
        app = _FakeApp(); fleet.register(app, registry_path=reg, models_dir=str(models), incidents_path=inc, workspace_dir=str(data))
        return app.fns['_fleet_detail'](pid, 0, 0, 'fleet', 0)
    if name == 'settings':
        return ui._settings_metrics('settings', 0, '', None)
    if name == 'events':
        return ui._events_body('events', 0, 'all')  # G2 V11：效益估算輸入（原第 3 個參數）已拿掉，只改呼叫、意圖不變
    if name == 'catalog':
        app = _FakeApp(); rw.register(app, data_dir=str(data), registry_path=reg, models_dir=str(models))
        return app.fns['catalog'](0, 0, 'data')
    if name == 'run':
        monkeypatch.setattr(demo, 'score_timeline', lambda *a, **k: (_ for _ in ()).throw(ValueError('no data source in test')))
        return ui._run('results', dict(process_id=pid, dataset='synthetic', bundle_path='ignored'), 'synthetic', 60)
    if name == 'history':  # 版本無法判斷的情境另見 test_storage_safety T30
        return ui._history_body(pid, 0)
    if name == 'dl_incidents':
        return ui._dl_incidents(1)
    raise AssertionError(name)


PAGES = {'home', 'fleet', 'settings', 'events'}


@pytest.mark.parametrize('state', sorted(TITLES))
@pytest.mark.parametrize('name', ['home', 'fleet', 'line_detail', 'settings', 'events', 'catalog', 'run', 'dl_incidents', 'history'])
def test_every_reader_survives_missing_or_corrupt_storage(tmp_path, monkeypatch, state, name):
    """T28 WHY：不整頁錯誤、不假裝空系統；頁面型讀取點要顯示第一層說明；任何讀取都不改動原檔位元組。"""
    ui, models, data, pid = _setup(tmp_path, monkeypatch, state)
    before = _bytes(models)
    out = _call(name, ui, models, data, pid, monkeypatch)
    text = str(out)
    if name in PAGES:
        assert TITLES[state] in text
    if name in ('home', 'fleet'):
        assert '還沒有可監看的製程' not in text and '尚無產線' not in text
    if name == 'events':
        assert '目前沒有符合條件的事件' not in text
    assert _bytes(models) == before


def test_engineer_commands_are_copy_paste_runnable(tmp_path, monkeypatch):
    """T29 WHY：現場 shell 的 `python` 多半不是 venv，複製貼上會 ModuleNotFoundError。"""
    from frontend import workbench as wb
    ui, models, data, pid = _setup(tmp_path, monkeypatch, 'registry_missing')
    from health_index.deploy import storage
    st = storage.inspect(storage.StorageContext(str(models), str(data), str(models / 'registry.json'),
                                                str(models / 'incidents.json'), False, ()))
    text = json.dumps(wb.storage_notices(st), default=lambda o: o.to_plotly_json() if hasattr(o, 'to_plotly_json') else str(o), ensure_ascii=False)
    assert f'"{sys.executable}" -m health_index.deploy.storage'.replace('\\', '\\\\').replace('"', '\\"') in text
    assert storage.cli('verify') == f'"{sys.executable}" -m health_index.deploy.storage verify'
