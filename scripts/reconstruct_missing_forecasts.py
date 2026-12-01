"""Reconstruct absent windows explicitly; never edit original forecast CSVs."""
import argparse
import json
import pandas as pd

from rt_forecast_dashboard.pipeline.run_daily import run_daily_forecast
from rt_forecast_dashboard.pipeline.check_forecast_complete import complete_forecast_groups, expected_groups
from rt_forecast_dashboard.pipeline.build_selected_ensembles import build_selected_ensembles
from rt_forecast_dashboard.retrospective import HistoricalWeatherReconstruction, ReconstructionStore, SOURCE, build_reconstruction_artifacts
from rt_forecast_dashboard.storage import ForecastStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', required=True)
    parser.add_argument('--end', required=True)
    parser.add_argument('--models', default='tso_reference,persistence,chronos2_online,xgboost_online,ridge_3mo_context,timesfm3_online,t0_gamma_online,timestral_online')
    parser.add_argument('--publish-only', action='store_true')
    parser.add_argument('--actuals', default='external/entsoe/data/dashboard/actuals_recent.parquet')
    args = parser.parse_args()
    days = pd.date_range(args.start,args.end,freq='D')
    if not len(days) or len(days)>7 or days[-1].date()>=pd.Timestamp.now(tz='Europe/Brussels').date():
        raise ValueError('Select 1–7 historical issue dates')
    original=ForecastStore(); store=ReconstructionStore(original)
    if args.publish_only:
        from pathlib import Path
        build_selected_ensembles(store,actuals_path=Path(args.actuals),run_dates=[str(day.date()) for day in days],
                                 source=SOURCE, only_missing=True)
        print(json.dumps(build_reconstruction_artifacts(original)),flush=True)
        for day in days:
            done=complete_forecast_groups(original.forecast_path(str(day.date())))|complete_forecast_groups(store.forecast_path(str(day.date())))
            missing=expected_groups()-done
            if missing: raise RuntimeError(f'{day.date()}: unreconstructed required groups {sorted(missing)}')
        return
    weather=HistoricalWeatherReconstruction()
    keys=set(args.models.split(','))
    for day in days:
        done=complete_forecast_groups(original.forecast_path(str(day.date())))|complete_forecast_groups(store.forecast_path(str(day.date())))
        output=run_daily_forecast(day.date(),model_keys=keys,clear_issues=False,store=store,
                                  weather_client=weather,completed_groups=done)
        print('Reconstructed',day.date(),len(output),'rows',flush=True)
        provenance_path=store.data_dir/'weather_provenance.json'
        evidence=json.loads(provenance_path.read_text()) if provenance_path.exists() else {}
        evidence.update(weather.provenance)
        provenance_path.write_text(json.dumps(evidence,indent=2))
        expected=expected_groups(keys)
        done |= complete_forecast_groups(store.forecast_path(str(day.date())))
        if expected-done: raise RuntimeError(f'{day.date()}: missing reconstructed groups {sorted(expected-done)}')


if __name__=='__main__':
    main()
