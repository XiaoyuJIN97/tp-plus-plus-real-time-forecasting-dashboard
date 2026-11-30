import numpy as np
import pandas as pd
import pytest
from rt_forecast_dashboard.data import danish_generation_context as d


def records(n=12):
    t=pd.date_range('2026-11-27T00:00Z',periods=n,freq='5min')
    return [{'Minutes5UTC':str(x),'PriceArea':'DK1','SolarPower':10.,'OnshoreWindPower':100.,'OffshoreWindPower':200.} for x in t]


def test_complete_published_hour_is_averaged():
    f=d.hourly_observations(records());assert len(f)==1 and f.wind_offshore.iloc[0]==200
    assert f.timestamp.iloc[0]==pd.Timestamp('2026-11-27T00:00Z')
    assert d.hourly_observations(records(11)).empty


def test_null_component_is_not_imputed_and_duplicates_do_not_inflate_coverage():
    r=records();r[0]['SolarPower']=None
    f=d.hourly_observations(r+r);assert len(f)==1 and np.isnan(f.solar.iloc[0]) and f.wind_onshore.iloc[0]==100
    r2=records();r2[0]['SolarPower']=5
    with pytest.raises(ValueError,match='Conflicting'):d.hourly_observations(records()+r2)


def test_cache_fills_only_missing_actuals_and_excludes_future(monkeypatch,tmp_path):
    path=tmp_path/'dk.parquet'
    times=pd.date_range('2026-11-27T00:00Z',periods=4,freq='h')
    pd.DataFrame({'timestamp':times,'zone':'DK1','solar':10.,'wind_onshore':100.,'wind_offshore':200.}).to_parquet(path)
    archived=pd.DataFrame({'timestamp':times[:1],'actual_mw':[999.]})
    monkeypatch.setattr(d,'download',lambda *a:pytest.fail('Covered cache must not query API'))
    f,a=d.fill_missing_context(archived,zone='DK1',target='wind_offshore',start=times[0],end=times[2],cache_path=path)
    assert f.actual_mw.tolist()==[999.,200.] and a['recovered_hours']==1
    assert f.timestamp.max()<times[2]


def test_download_is_cached_for_all_targets_and_areas(monkeypatch,tmp_path):
    times=pd.date_range('2026-11-27T00:00Z',periods=2,freq='h');calls=[]
    data=pd.DataFrame({'timestamp':list(times)*2,'zone':['DK1']*2+['DK2']*2,'solar':10.,'wind_onshore':100.,'wind_offshore':200.})
    monkeypatch.setattr(d,'download',lambda *args:(calls.append(args) or data))
    blank=pd.DataFrame(columns=['timestamp','actual_mw']);path=tmp_path/'dk.parquet'
    for zone,target in [('DK1','solar'),('DK2','wind_offshore')]:
        f,a=d.fill_missing_context(blank,zone=zone,target=target,start=times[0],end=times[1],cache_path=path)
        assert len(f)==1 and a['recovered_hours']==1
    assert len(calls)==1


def test_client_integrates_published_context_without_network(monkeypatch,tmp_path):
    from datetime import date
    from types import SimpleNamespace
    from rt_forecast_dashboard.data.entsoe_client import EntsoeForecastClient
    from rt_forecast_dashboard.time_utils import brussels_cutoff_timestamp
    end=brussels_cutoff_timestamp(date(2026,11,29));t=pd.date_range(end-pd.Timedelta(hours=120),end,freq='h',inclusive='left')
    cache=tmp_path/'context_recovery/dk_generation.parquet';cache.parent.mkdir()
    pd.DataFrame({'timestamp':t,'zone':'DK1','solar':10.,'wind_onshore':100.,'wind_offshore':200.}).to_parquet(cache)
    class Archive:
        def fetch_actuals(self,**kw):return pd.DataFrame({'timestamp':t[:10],'actual_mw':123.})
        def fetch_forecast(self,**kw):return pd.DataFrame({'timestamp':t,'tso_forecast_mw':150.})
    monkeypatch.setattr('rt_forecast_dashboard.data.entsoe_client.ForecastStore',lambda:SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(d,'download',lambda *a:pytest.fail('No API call for cached context'))
    client=EntsoeForecastClient(api_key='test',demo_mode=False);client.archive=Archive()
    f=client.fetch_actual_context(run_date=date(2026,11,29),zone='DK1',zone_code='DK_1',target='wind_offshore',context_hours=48)
    assert len(f)==48 and f.actual_mw.eq(200).all()
    assert client.context_recovery_audit['recovered_hours']>48


def test_known_small_internal_measurement_gap_does_not_trigger_repeated_download(monkeypatch,tmp_path):
    t=pd.date_range('2026-11-27T00:00Z',periods=5,freq='h');path=tmp_path/'cache.parquet'
    pd.DataFrame({'timestamp':t[[0,1,3,4]],'zone':'DK1','solar':10.,'wind_onshore':100.,'wind_offshore':200.}).to_parquet(path)
    monkeypatch.setattr(d,'download',lambda *a:pytest.fail('Do not redownload the same small internal gap'))
    f,a=d.fill_missing_context(pd.DataFrame(columns=['timestamp','actual_mw']),zone='DK1',target='solar',start=t[0],end=t[-1]+pd.Timedelta(hours=1),cache_path=path)
    assert f.actual_mw.isna().sum()==1 and a['recovered_hours']==4
