import numpy as np
import pandas as pd
from rt_forecast_dashboard.ui.analytics import missing_forecast_periods


def test_observations_and_duplicates_do_not_hide_missing_forecasts():
    times = pd.date_range("2026-11-25 22:00Z", "2026-11-28 17:00Z", freq="h")
    frame = pd.DataFrame({"timestamp": times, "forecast_mw": np.nan, "actual_mw": 100.0})
    frame.loc[[0, len(frame)-1], "forecast_mw"] = 90.0
    frame = pd.concat([frame, frame.iloc[[0]]]).sample(frac=1, random_state=1)
    assert missing_forecast_periods(frame) == [(pd.Timestamp("2026-11-25 23:00Z"), pd.Timestamp("2026-11-28 17:00Z"), 66)]


def test_dst_transition_is_continuous_in_utc():
    for start in ["2026-10-25 00:00Z", "2026-03-29 00:00Z"]:
        times = pd.date_range(start, periods=6, freq="h").tz_convert("Europe/Brussels")
        assert missing_forecast_periods(pd.DataFrame({"timestamp": times, "forecast_mw": 1.0})) == []


def test_no_invented_boundary_coverage():
    assert missing_forecast_periods(pd.DataFrame()) == []
    frame = pd.DataFrame({"timestamp": ["2026-11-27 00:00Z"], "forecast_mw": [np.nan]})
    assert missing_forecast_periods(frame) == []
