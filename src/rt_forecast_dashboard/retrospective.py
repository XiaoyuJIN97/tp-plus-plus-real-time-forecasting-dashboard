"""Explicit, separately stored reconstruction using revised historical weather.

Never used as an automatic fallback for online or original-vintage replay.
Reconstruction rows are for display, not production scoring or calibration.
"""
from __future__ import annotations

from datetime import datetime, UTC
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

from rt_forecast_dashboard.conformal import conformal_intervals, KEYS
from rt_forecast_dashboard.data.weather_client import OpenMeteoClient
from rt_forecast_dashboard.data.weather_archive import TARGET_MAP
from rt_forecast_dashboard.storage import ForecastStore
from rt_forecast_dashboard.time_utils import brussels_cutoff_timestamp

SOURCE = "retrospective_weather_reconstruction"


def fill_display_gaps(original: pd.DataFrame, reconstructed: pd.DataFrame) -> pd.DataFrame:
    """Original rows always win; reconstruction can only fill absent keys."""
    if reconstructed.empty:
        return original.copy()
    if original.empty:
        return reconstructed.copy()
    original = original.copy()
    reconstructed = reconstructed.copy()
    for frame in (original, reconstructed):
        frame['timestamp'] = pd.to_datetime(frame.timestamp, utc=True)
        frame['run_date'] = frame.run_date.astype(str)
    existing = pd.MultiIndex.from_frame(original[KEYS])
    extra = reconstructed.loc[~pd.MultiIndex.from_frame(reconstructed[KEYS]).isin(existing)]
    return pd.concat([original, extra], ignore_index=True)


class HistoricalWeatherReconstruction(OpenMeteoClient):
    reconstruction_source = SOURCE

    def __init__(self):
        super().__init__(demo_mode=False)
        self.provenance = {}
        self._frames = {}
        self.retrieved = datetime.now(UTC).isoformat()
        self.commit = subprocess.check_output(
            ['git', '-C', str(self.archive.root), 'rev-parse', 'HEAD'], text=True).strip()

    def _fetch(self, zone, target, start, hours, *, context=False):
        key = (zone, target, start.isoformat(), hours)
        if key not in self._frames:
            frame = self.archive.fetch_weather(zone=zone, target=target, start=start, hours=hours)
            if frame.empty:
                raise ValueError(f'No revised archived weather for {zone}/{target}')
            frame['timestamp'] = pd.to_datetime(frame.timestamp, utc=True)
            # The normal pipeline requests 72 surplus context hours. Its actual
            # model context is the final 2208; surplus alone need not exist.
            required = pd.date_range(start + pd.Timedelta(hours=72 if context else 0),
                                     periods=hours-72 if context else hours, freq='h')
            numeric = frame.drop(columns='timestamp').apply(pd.to_numeric, errors='coerce')
            if numeric.empty or not np.isfinite(numeric.set_axis(frame.timestamp).reindex(required).to_numpy(float)).all():
                raise ValueError(f'Revised archive does not cover required weather grid for {zone}/{target}')
            evidence = dict(policy='retrospective_revised_weather_v1',
                            archive_commit=self.commit, retrieved_at_utc=self.retrieved,
                            archive_path=f'data/raw/{zone}/{TARGET_MAP[target]}/{start.year}.csv',
                            used_frame_sha256=hashlib.sha256(frame.to_csv(index=False).encode()).hexdigest(),
                            original_issue_weather=False,
                            warning='Revised merged historical weather proxy; TSO/actual revision vintages are not certified')
            frame.attrs['weather_vintage'] = evidence
            self._frames[key] = frame
            self.provenance['|'.join(map(str,key))] = evidence
        return self._frames[key].copy()

    def fetch_future_weather(self, *, run_date, zone, points, target, horizon_hours):
        return self._fetch(zone, target, brussels_cutoff_timestamp(run_date), horizon_hours)

    def fetch_context_weather(self, *, run_date, zone, points, target, context_hours):
        return self._fetch(zone, target, brussels_cutoff_timestamp(run_date)-pd.Timedelta(hours=context_hours),
                           context_hours, context=True)


class ReconstructionStore(ForecastStore):
    """Write separately, but provide original history to ensemble weighting."""
    def __init__(self, original: ForecastStore):
        self.original = original
        super().__init__(original.data_dir/'reconstruction')

    def reconstructed(self):
        return super().read_forecasts()

    def read_forecasts(self):
        return fill_display_gaps(self.original.read_forecasts(), self.reconstructed())


def build_reconstruction_artifacts(original: ForecastStore):
    """Calibrate displays using only completed original-history errors."""
    store = ReconstructionStore(original)
    reconstructed = store.reconstructed()
    if reconstructed.empty:
        raise ValueError('No reconstructed forecasts to publish')
    baseline = original.read_forecasts()
    # Genuine forecasts recovered later take precedence even over prior repairs.
    combined = fill_display_gaps(baseline, reconstructed)
    reconstructed = combined[combined.source.eq(SOURCE)].copy()
    baseline_actuals = baseline.dropna(subset=['actual_mw']).copy()
    actual_path = original.dashboard_dir()/'actuals_recent.parquet'
    actuals = pd.read_parquet(actual_path) if actual_path.exists() else baseline_actuals
    lookup = pd.concat([baseline_actuals[['zone','target','timestamp','actual_mw']],
                        actuals[['zone','target','timestamp','actual_mw']]], ignore_index=True)
    lookup['timestamp'] = pd.to_datetime(lookup.timestamp, utc=True)
    lookup = lookup.dropna(subset=['actual_mw']).drop_duplicates(['zone','target','timestamp'], keep='last')
    reconstructed['timestamp'] = pd.to_datetime(reconstructed.timestamp, utc=True)
    reconstructed = reconstructed.drop(columns='actual_mw').merge(lookup, on=['zone','target','timestamp'], how='left')
    from rt_forecast_dashboard.ui.analytics import valid_online_forecasts
    baseline = valid_online_forecasts(baseline)
    display = reconstructed.copy()
    display['actual_mw'] = np.nan  # reconstructed errors never enter calibration
    bands = conformal_intervals(fill_display_gaps(baseline, display))
    selected = pd.MultiIndex.from_frame(bands[KEYS]).isin(pd.MultiIndex.from_frame(reconstructed[KEYS]))
    bands = bands.loc[selected].drop(columns='actual_mw').merge(reconstructed[KEYS+['actual_mw','source']], on=KEYS, how='left')
    directory = original.dashboard_dir(); directory.mkdir(parents=True, exist_ok=True)
    for name, frame in [('retrospective_forecasts.parquet', reconstructed), ('retrospective_conformal.parquet', bands)]:
        temporary = directory/(name+'.tmp'); frame.to_parquet(temporary,index=False); temporary.replace(directory/name)
    status = dict(source=SOURCE, generated_at_utc=datetime.now(UTC).isoformat(),
                  rows=len(reconstructed), runs=sorted(reconstructed.run_date.unique()),
                  groups=int(reconstructed.groupby(['run_date','zone','target','model']).ngroups),
                  online_scores_included=False, original_forecasts_overwritten=False,
                  weather='Revised historical weather proxy; not original issue-time forecast weather',
                  calibration='Prior completed original history only; reconstructed errors excluded',
                  input_limitations='TSO and actuals use available archived revisions, not certified original vintages')
    (directory/'retrospective_status.json').write_text(json.dumps(status,indent=2)+'\n')
    return status
