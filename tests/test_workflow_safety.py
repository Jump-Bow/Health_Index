"""WHY: eligibility and frozen transformation must survive the wizard workflow."""
import numpy as np
import pytest

from frontend import batch_wizard as bw
from health_index.batch_avm.quality import golden_eligibility


def test_stable_offspec_and_unknown_quality_are_not_golden():
    audit = golden_eligibility([0, 1, 2], [0, 1, 2], [0], np.array([1., 999., 2.]))
    assert audit["eligible"] == [0]
    assert "quality_not_confirmed" in audit["per_batch"][1]["reasons"]
    assert "quality_not_confirmed" in audit["per_batch"][2]["reasons"]
    assert len(audit["per_batch"]) == 3  # Exclusion does not delete validation evidence.


def test_quality_gate_blocks_unreviewed_step_six():
    assert bw.guard_next(6, {})[0] == 6


def test_job_cannot_be_combined_with_another_cut():
    tok = bw.do_cut("tep_fleet", "A", None, "2026-03-01 08:00", 10)
    cols = bw._CUT[tok]["x_columns"]
    result = bw.convert_cells(tok, cols, ["mean", "std"], 5.)
    job = next(bw._token)
    bw._JOBS[job] = {**result, "done": True, "error": None}
    other = bw.do_cut("tep_fleet", "A", None, "2026-03-01 08:00", 10)
    with pytest.raises(ValueError, match="來源|source"):
        bw.fit_from_job(job, other, [0, 1])


def test_model_freezes_trim_duration_source_and_training_end():
    tok = bw.do_cut("tep_fleet", "A", None, "2026-03-01 08:00", 10)
    c = bw._CUT[tok]
    cols = c["x_columns"]
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, cols, ["mean", "std"], 5.), "done": True, "error": None}
    rows = list(range(len(c["spans"])))
    model = bw.fit_from_job(job, tok, rows, stable_batches=rows, qualified_batches=rows,
                             review_note="Synthetic fixture qualification, not plant evidence")
    with pytest.raises(ValueError, match="不一致"):
        bw.score_test_interval("tep_fleet", "A", "2026-03-01 08:00", None, 10,
                               model, cols, ["mean", "std"], 10.)
    with pytest.raises(ValueError, match="訓練|training"):
        bw.score_test_interval("tep_fleet", "A", None, "2026-03-01 08:00", 10,
                               model, cols, ["mean", "std"], 5.)
