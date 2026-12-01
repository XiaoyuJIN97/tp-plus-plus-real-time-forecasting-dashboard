import json
from datetime import date
import numpy as np
import pandas as pd
import pytest
from rt_forecast_dashboard.retrospective import (SOURCE, fill_display_gaps, ReconstructionStore,
    HistoricalWeatherReconstruction, build_reconstruction_artifacts)
from rt_forecast_dashboard.storage import ForecastStore
from rt_forecast_dashboard.time_utils import brussels_cutoff_timestamp, forecast_horizon_hours
from rt_forecast_dashboard.ui.analytics import valid_online_forecasts
from rt_forecast_dashboard.ui.charts import conformal_forecast_chart


def run(day, source='online', forecast=8., actual=10.):
    start=brussels_cutoff_timestamp(pd.Timestamp(day).date())
    times=pd.date_range(start,periods=forecast_horizon_hours(day),freq='h')
    return pd.DataFrame(dict(run_date=day,run_at='2026-12-01T10:00:00Z',zone='BE',target='wind_offshore',
        model='chronos2_online',model_label='Chronos2',timestamp=times,forecast_mw=forecast,actual_mw=actual,
        source=source,context_hours=2208,context_end=start-pd.Timedelta(hours=1)))


def test_original_forecasts_always_win():
    original=run('2026-11-25')
    repaired=pd.concat([run('2026-11-25',SOURCE,100),run('2026-11-26',SOURCE,200)])
    result=fill_display_gaps(original,repaired)
    assert len(result)==60
    assert result[result.run_date.eq('2026-11-25')].forecast_mw.eq(8).all()
    assert result[result.run_date.eq('2026-11-26')].source.eq(SOURCE).all()


def test_scoring_excludes_reconstruction_unless_display_explicitly_opts_in():
    frame=run('2026-11-25',SOURCE)
    assert valid_online_forecasts(frame).empty
    assert len(valid_online_forecasts(frame,include_reconstructions=True))==30


def test_storage_and_calibration_are_separate(tmp_path):
    original=ForecastStore(tmp_path)
    for day in pd.date_range('2026-10-25','2026-11-24'):
        frame=run(str(day.date())); original.append_forecasts(frame,str(day.date()))
    before={p.name:p.read_bytes() for p in (tmp_path/'forecasts').glob('*.csv')}
    reconstructed=ReconstructionStore(original)
    for day in ['2026-11-25','2026-11-26','2026-11-27']:
        reconstructed.append_forecasts(run(day,SOURCE,1000,1e9),day)
    status=build_reconstruction_artifacts(original)
    bands=pd.read_parquet(original.dashboard_dir()/'retrospective_conformal.parquet')
    assert len(bands)==90 and bands.source.eq(SOURCE).all()
    assert np.allclose(bands.upper_80-bands.forecast_mw,2.)
    assert bands.calibration_last_delivery.max()<pd.Timestamp('2026-11-26',tz='UTC')
    assert not bands.actual_mw.eq(1e9).any()  # only genuine observed targets are used
    assert status['online_scores_included'] is False
    assert before=={p.name:p.read_bytes() for p in (tmp_path/'forecasts').glob('*.csv')}
    assert not original.dashboard_forecast_path().exists()


def test_retrospective_plot_has_distinct_forecast_trace():
    frame=pd.concat([run('2026-11-24'),run('2026-11-25',SOURCE)])
    frame=frame.sort_values(['run_date']).drop_duplicates('timestamp',keep='first')
    frame['lower_80']=frame.forecast_mw-1; frame['upper_80']=frame.forecast_mw+1
    fig=conformal_forecast_chart(frame,levels=[80])
    repair=[trace for trace in fig.data if trace.name=='Forecast (retrospective)']
    assert repair and all(trace.line.dash=='dash' for trace in repair)
    assert any(trace.name=='Forecast' and trace.line.dash=='solid' for trace in fig.data)
    assert len([trace for trace in fig.data if trace.name=='Actual']) == 1


def test_reconstruction_weather_is_explicit_and_checks_full_grid():
    start=pd.Timestamp('2026-11-25T17:00:00Z')
    class Archive:
        def fetch_weather(self,**kwargs):
            return pd.DataFrame({'timestamp':pd.date_range(start,periods=30,freq='h'),'wind_speed_100m_ms_p1':5.})
    client=HistoricalWeatherReconstruction.__new__(HistoricalWeatherReconstruction)
    client.archive=Archive();client._frames={};client.provenance={};client.commit='test-commit';client.retrieved='2026-12-01T10:00Z'
    frame=client.fetch_future_weather(run_date=date(2026,11,25),zone='BE',points=[],target='wind_offshore',horizon_hours=30)
    assert frame.attrs['weather_vintage']['original_issue_weather'] is False
    assert frame.attrs['weather_vintage']['policy']=='retrospective_revised_weather_v1'
    with pytest.raises(ValueError,match='does not cover'):
        client.fetch_future_weather(run_date=date(2026,11,25),zone='BE',points=[],target='wind_offshore',horizon_hours=31)
