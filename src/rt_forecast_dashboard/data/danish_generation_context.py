"""Published Energinet generation as an explicit missing-context fallback.

Never replaces finite ENTSO-E observations. Only complete, finite 12-point
five-minute hours are accepted. This is realtime TSO measurement/estimation,
not the ENTSO-E settled series and not synthetic forecast-based imputation.
"""
from datetime import UTC,datetime
import json,re,time
from pathlib import Path
import numpy as np
import pandas as pd
import requests

URL='https://api.energidataservice.dk/dataset/ElectricityProdex5MinRealtime'
FIELDS={'solar':'SolarPower','wind_onshore':'OnshoreWindPower','wind_offshore':'OffshoreWindPower'}
SOURCE='energinet_5min_complete_hour_context'


def hourly_observations(records):
    required=['Minutes5UTC','PriceArea',*FIELDS.values()]
    f=pd.DataFrame(records)
    if f.empty:return pd.DataFrame(columns=['timestamp','zone',*FIELDS])
    if set(required)-set(f):raise ValueError('Energinet response is missing generation columns')
    f=f[required].copy();f['timestamp']=pd.to_datetime(f.Minutes5UTC,utc=True,errors='raise')
    if not f.PriceArea.isin(['DK1','DK2']).all():raise ValueError('Unexpected Energinet price area')
    if not f.timestamp.eq(f.timestamp.dt.floor('5min')).all():raise ValueError('Measurements must align to five-minute UTC intervals')
    for field in FIELDS.values():f[field]=pd.to_numeric(f[field],errors='coerce')
    if f.groupby(['PriceArea','timestamp'])[list(FIELDS.values())].nunique(dropna=False).gt(1).any().any():raise ValueError('Conflicting Energinet observations')
    f=f.drop_duplicates(['PriceArea','timestamp']);f['hour']=f.timestamp.dt.floor('h')
    out=[]
    for (zone,hour),g in f.groupby(['PriceArea','hour']):
        if len(g)!=12:continue
        row={'timestamp':hour,'zone':zone}
        for target,field in FIELDS.items():
            values=g[field].to_numpy(dtype=float)
            row[target]=float(values.mean()) if np.isfinite(values).all() else np.nan
        out.append(row)
    return pd.DataFrame(out,columns=['timestamp','zone',*FIELDS])


def download(start,end):
    # Energinet filters start/end in Danish local time; output timestamp is UTC.
    params={'start':pd.Timestamp(start).tz_convert('Europe/Copenhagen').strftime('%Y-%m-%dT%H:%M'),
            'end':pd.Timestamp(end).tz_convert('Europe/Copenhagen').strftime('%Y-%m-%dT%H:%M'),
            'filter':json.dumps({'PriceArea':['DK1','DK2']}),'columns':','.join(['Minutes5UTC','PriceArea',*FIELDS.values()]),
            'sort':'Minutes5UTC ASC','limit':0}
    for attempt in range(2):
        r=requests.get(URL,params=params,timeout=45)
        if r.status_code!=429:break
        if attempt:break
        match=re.search(r'(\d+) seconds',r.text)
        delay=int(r.headers.get('Retry-After') or (match.group(1) if match else 60))
        # Keep the wait bounded; a later workflow run can retry a long throttle.
        if delay>55:raise RuntimeError('Energinet rate limited; retry collection later')
        time.sleep(max(delay,1))
    r.raise_for_status()
    f=hourly_observations(r.json().get('records',[]))
    if not f.empty:f=f[f.timestamp.ge(start)&f.timestamp.lt(end)].copy()
    f['retrieved_at_utc']=datetime.now(UTC).isoformat(timespec='seconds')
    return f


def fill_missing_context(archived,*,zone,target,start,end,cache_path):
    """Return observations restricted to the requested as-of context and an audit."""
    audit={'source':SOURCE,'recovered_hours':0}
    if zone not in ['DK1','DK2'] or target not in FIELDS:return archived,audit
    index=pd.date_range(start,end,freq='h',inclusive='left')
    current=archived.copy();current['timestamp']=pd.to_datetime(current.timestamp,utc=True)
    current=current.drop_duplicates('timestamp',keep='last').set_index('timestamp').actual_mw.reindex(index)
    missing=current.index[current.isna()]
    if not len(missing):return archived,audit
    path=Path(cache_path)
    saved=pd.read_parquet(path) if path.exists() else pd.DataFrame()
    if not saved.empty:saved['timestamp']=pd.to_datetime(saved.timestamp,utc=True)
    def values(frame):
        if frame.empty:return pd.Series(dtype=float)
        return frame[frame.zone.eq(zone)].set_index('timestamp')[target].sort_index()
    known=values(saved)
    unresolved=missing[known.reindex(missing).isna()]
    refreshed=pd.to_datetime(saved.get('retrieved_at_utc',pd.Series(dtype=str)),utc=True,errors='coerce').max()
    recently_checked=bool(pd.notna(refreshed) and refreshed>=pd.Timestamp.now(tz='UTC')-pd.Timedelta(minutes=5) and not saved.empty and saved.timestamp.min()<=unresolved.min()) if len(unresolved) else False
    needs_download=bool(len(unresolved) and (saved.empty or len(unresolved)>48 or unresolved.min()<saved.timestamp.min() or unresolved.max()>saved.timestamp.max()))
    if needs_download and not recently_checked:
        # Include all currently published observations in one batched request
        # so consecutive historical replays/models reuse the same cached data.
        stop=max(pd.Timestamp.now(tz='UTC').floor('h'),end)
        fetched=download(unresolved.min()-pd.Timedelta(hours=48),stop)
        saved=pd.concat([saved,fetched],ignore_index=True)
        if not saved.empty:
            saved=saved.sort_values('timestamp').drop_duplicates(['zone','timestamp'],keep='last')
            path.parent.mkdir(parents=True,exist_ok=True)
            temp=path.with_suffix('.tmp');saved.to_parquet(temp,index=False);temp.replace(path)
            known=values(saved)
    replacement=known.reindex(missing).dropna()
    result=current.copy()
    result.loc[replacement.index]=replacement.to_numpy()
    audit.update(recovered_hours=len(replacement),cache=str(path),measurement_definition='TSO realtime measurements/estimates; complete hourly mean of 12 five-minute records')
    return result.rename('actual_mw').rename_axis('timestamp').reset_index(),audit
