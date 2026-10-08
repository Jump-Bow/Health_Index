"""WHY：圖表限點只能改顯示，不能跳過評分窗或改變持續告警的時間語義。"""

from health_index.deploy.demo import build_and_save_model, score_timeline


def test_persistence_disclosed_when_subsampled(tmp_path):
    """max_windows 小仍評估全部相鄰窗，故沒有跨空檔的假連續告警。"""
    r = build_and_save_model("synthetic", golden=(0, 300), models_dir=str(tmp_path), created_at="t", seed=5)
    tl = score_timeline(r["bundle_path"], "synthetic", window=60, max_windows=8, seed=5, stop_gap_minutes=30)
    assert tl["subsampled"] is True and tl["step"] == tl["window"]
    assert tl["persistence_spans_gaps"] is False
    assert tl["persistence_note"] is None
    assert tl["n_evaluated_windows"] > len(tl["points"])


def test_no_persistence_disclosure_when_full_coverage(tmp_path):
    """不降採樣（step==window，全覆蓋）→ persistence_spans_gaps=False、無口徑揭露（不過度標註）。"""
    r = build_and_save_model("synthetic", golden=(0, 300), models_dir=str(tmp_path), created_at="t", seed=5)
    tl = score_timeline(r["bundle_path"], "synthetic", window=60, max_windows=1000, seed=5, stop_gap_minutes=30)
    assert tl["subsampled"] is False and tl["step"] == tl["window"]
    assert tl["persistence_spans_gaps"] is False and tl["persistence_note"] is None
