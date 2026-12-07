"""Archive holes must not hide realized observations already stored locally."""
from datetime import date
import numpy as np
import pandas as pd
from rt_forecast_dashboard.data.entsoe_client import EntsoeForecastClient
from rt_forecast_dashboard.context_quality import repair_context
from rt_forecast_dashboard.time_utils import brussels_cutoff_timestamp


def client_with_frames(monkeypatch, actual, forecast, stored):
    client=EntsoeForecastClient(api_key=None,demo_mode=False)
    class Archive:
        def fetch_actuals(self,**kwargs):return actual.copy()
        def fetch_forecast(self,**kwargs):return forecast.copy()
    client.archive=Archive()
    monkeypatch.setattr(client,'_stored_actual_context',lambda **kwargs:stored.copy())
    return client


def test_internal_holes_use_saved_actuals_before_imputation(monkeypatch):
    end=brussels_cutoff_timestamp(date(2026,12,6))
    grid=pd.date_range(end-pd.Timedelta(hours=100),end,freq='h',inclusive='left')
    # Plenty of archive rows, but 51 internal missing hours in the last 60.
    actual=pd.DataFrame({'timestamp':grid,'actual_mw':100.})
    actual.loc[41:91,'actual_mw']=np.nan
    forecast=pd.DataFrame({'timestamp':grid,'tso_forecast_mw':150.})
    stored=pd.DataFrame({'timestamp':grid,'actual_mw':200.,'tso_forecast_mw':999.})
    client=client_with_frames(monkeypatch,actual,forecast,stored)
    result=client.fetch_actual_context(run_date=date(2026,12,6),zone='BE',zone_code='BE',target='load',context_hours=60)
    fixed,quality=repair_context(result,expected_end=end-pd.Timedelta(hours=1),context_hours=60)
    assert quality.imputed_hours==0
    assert fixed.actual_mw.eq(200).sum()==51
    assert fixed.actual_mw.eq(100).sum()==9
    assert fixed.tso_forecast_mw.eq(150).all()
    assert fixed.timestamp.iloc[0]==grid[40] and fixed.timestamp.iloc[-1]==grid[-1]


def test_absent_forecast_archive_still_recovers_saved_actuals(monkeypatch):
    end=brussels_cutoff_timestamp(date(2026,12,6))
    grid=pd.date_range(end-pd.Timedelta(hours=4),end,freq='h',inclusive='left')
    actual=pd.DataFrame({'timestamp':grid[:1],'actual_mw':[123.]})
    forecast=pd.DataFrame(columns=['timestamp','tso_forecast_mw'])
    stored=pd.DataFrame({'timestamp':grid,'actual_mw':200.,'tso_forecast_mw':150.})
    client=client_with_frames(monkeypatch,actual,forecast,stored)
    result=client.fetch_actual_context(run_date=date(2026,12,6),zone='BE',zone_code='BE',target='load',context_hours=4)
    assert result.actual_mw.tolist()==[123.,200.,200.,200.]
    assert result.tso_forecast_mw.eq(150).all()


def test_saved_future_actuals_cannot_fill_missing_tail(monkeypatch):
    end=brussels_cutoff_timestamp(date(2026,12,6))
    grid=pd.date_range(end-pd.Timedelta(hours=5),end+pd.Timedelta(hours=1),freq='h')
    actual=pd.DataFrame({'timestamp':grid[:4],'actual_mw':100.})
    forecast=pd.DataFrame({'timestamp':grid,'tso_forecast_mw':150.})
    stored=pd.DataFrame({'timestamp':grid[5:],'actual_mw':999.,'tso_forecast_mw':999.})
    client=client_with_frames(monkeypatch,actual,forecast,stored)
    result=client.fetch_actual_context(run_date=date(2026,12,6),zone='BE',zone_code='BE',target='load',context_hours=4)
    assert len(result)==4 and result.timestamp.max()<end
    assert result.actual_mw.iloc[-1]!=result.actual_mw.iloc[-1]  # missing, not shifted or future-filled
    assert result.timestamp.min()==end-pd.Timedelta(hours=4)
