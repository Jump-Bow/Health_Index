"""WHY: replay must preserve measured X/Y pairs and never invent a missing clock."""
import numpy as np
import pandas as pd
import pytest

from health_index.adapters import steel


def write_source(tmp_path, dates):
    frame = pd.DataFrame({c: np.arange(len(dates)) + j * 10 for j, c in enumerate(steel.X_COLUMNS)})
    frame['Usage_kWh'] = np.arange(len(dates)) + 100
    frame['date'] = dates
    frame.to_csv(tmp_path / 'steel.csv', index=False)
    return frame


def test_source_midnight_is_sorted_without_changing_dates_or_xy_pairs(tmp_path):
    raw = write_source(tmp_path, ['01/01/2018 00:15', '01/01/2018 23:45',
                                  '01/01/2018 00:00', '02/01/2018 00:15'])
    ds, gt = steel.load(data_dir=str(tmp_path), golden_frac=.5)
    expected = pd.to_datetime(raw.date, dayfirst=True).sort_values()
    assert list(ds.frame.timestamp) == list(expected)
    assert list(ds.frame.y_timestamp) == list(expected)
    np.testing.assert_array_equal(ds.frame[list(steel.X_COLUMNS)].to_numpy(),
                                  raw.loc[expected.index, list(steel.X_COLUMNS)].to_numpy())
    assert ds.frame.y_value.tolist() == [102, 100, 101, 103]
    assert ds.frame.loc[gt.golden_mask, 'y_value'].tolist() == [102, 100]


@pytest.mark.parametrize('dates', [
    ['01/01/2018 00:15', 'not a date', '01/01/2018 00:45'],
    ['01/01/2018 00:15', '01/01/2018 00:15', '01/01/2018 00:45'],
    [1, 2, 3],
    ['01/01/2018', '02/01/2018', '03/01/2018'],
])
def test_bad_or_duplicate_source_time_is_not_replaced_with_invented_grid(tmp_path, dates):
    write_source(tmp_path, dates)
    with pytest.raises(ValueError, match='時間'):
        steel.load(data_dir=str(tmp_path))
