from __future__ import annotations

from rt_forecast_dashboard.time_utils import forecast_horizon_hours

from pathlib import Path

import numpy as np
import pandas as pd

from rt_forecast_dashboard.config import model_registry
from rt_forecast_dashboard.time_utils import brussels_cutoff_timestamp, latest_complete_run_date


TP_ROOT = Path("/Users/xiaoyujin/Desktop/TP++")
DAY_AHEAD_HOURS = 30
ONLINE_CONTEXT_HOURS = 2208
MODEL_FAMILY_ORDER = ["Ensembled model", "Chronos2", "TimesFM3", "T0 Gamma", "Timestral", "Ridge", "XGBoost", "TSO forecast", "Persistence"]
MODEL_FAMILY_RANK = {family: rank for rank, family in enumerate(MODEL_FAMILY_ORDER)}


def _normal_model_family(value: object) -> str:
    text = str(value).strip()
    lowered = text.lower().replace("_", " ")
    if "chronos" in lowered:
        return "Chronos2"
    if "ensemble" in lowered:
        return "Ensembled model"
    if "t0 gamma" in lowered:
        return "T0 Gamma"
    if "timestral" in lowered:
        return "Timestral"
    if "timesfm" in lowered:
        return "TimesFM3"
    if "ridge" in lowered:
        return "Ridge"
    if "tabpfn" in lowered:
        return "TabPFN"
    if "xgboost" in lowered:
        return "XGBoost"
    if lowered.startswith("tso") or "tso forecast" in lowered:
        return "TSO forecast"
    if "persistence" in lowered or lowered == "daily":
        return "Persistence"
    return text


def online_enabled_model_families(target: str) -> list[str]:
    families = []
    for model_key, config in model_registry().items():
        if model_key == "tabpfn_online" or not config.get("enabled", False) or target not in config.get("targets", []):
            continue
        families.append(_normal_model_family(config.get("label", model_key)))
    known = [family for family in MODEL_FAMILY_ORDER if family in set(families)]
    return known + sorted(set(families)-set(MODEL_FAMILY_ORDER))


def load_historical_accuracy(target: str) -> pd.DataFrame:
    if target == "load":
        path = TP_ROOT / "Load_forecast_new/load_forecast_outputs_daily_18utc_2024_2025_4p_weather/csv/accuracy_metrics.csv"
        if not path.exists():
            return pd.DataFrame()
        frame = pd.read_csv(path)
        frame["target"] = "load"
        frame["display_model"] = frame["model"]
        return frame[["target", "country", "display_model", "base_model", "case", "MAE", "RMSE", "MAPE", "R2", "n"]]

    if target == "solar":
        folder = TP_ROOT / "Solar_forecast_tabpfn_new/solar_weather_tso_cov_outputs/csv"
        rows = []
        for path in folder.glob("*_Solar_*_accuracy_summary.csv"):
            frame = pd.read_csv(path)
            if frame.empty:
                continue
            row = frame.iloc[0].to_dict()
            model = row["model"]
            rows.append(
                {
                    "target": "solar",
                    "country": row["country"],
                    "display_model": model,
                    "base_model": str(model).split("_", 1)[0],
                    "case": str(model).split("_", 1)[1] if "_" in str(model) else "Baseline",
                    "MAE": row["MAE"],
                    "RMSE": row["RMSE"],
                    "MAPE": row["MAPE"],
                    "R2": row["R2"],
                    "n": row["n"],
                }
            )
        return pd.DataFrame(rows)

    if target in {"wind_onshore", "wind_offshore"}:
        name = "onshore" if target == "wind_onshore" else "offshore"
        path = TP_ROOT / f"Wind_forecast_new/outputs/latest_selected_wind_comparisons/{name}_six_case_accuracy_table.csv"
        if not path.exists():
            return pd.DataFrame()
        frame = pd.read_csv(path)
        frame["target"] = target
        frame["display_model"] = frame["Selected model"]
        frame["base_model"] = frame["model_family"]
        frame["n"] = frame["n_samples"]
        rows = [frame[["target", "country", "display_model", "base_model", "case", "MAE", "RMSE", "MAPE", "R2", "n"]]]
        wind_name = "Wind_Onshore" if target == "wind_onshore" else "Wind_Offshore"
        for country in ["BE", "FR", "DE", "NL", "DK1", "DK2", "ES", "PT"]:
            for case_name, display_name in [
                ("XGBoost_Wind100mCovariates", "XGBoost + 100m wind"),
                ("XGBoost_NoCovariates", "XGBoost"),
            ]:
                summary_path = TP_ROOT / f"Wind_forecast_new/outputs/wind_forecast/{country}/{wind_name}/{case_name}/accuracy/summary.csv"
                if not summary_path.exists():
                    continue
                summary = pd.read_csv(summary_path)
                if summary.empty:
                    continue
                row = summary.iloc[0]
                rows.append(
                    pd.DataFrame(
                        [
                            {
                                "target": target,
                                "country": country,
                                "display_model": display_name,
                                "base_model": "XGBoost",
                                "case": case_name.replace("XGBoost_", ""),
                                "MAE": row["MAE"],
                                "RMSE": row["RMSE"],
                                "MAPE": row["MAPE"],
                                "R2": row["R2"],
                                "n": row["n_samples"],
                            }
                        ]
                    )
                )
        return pd.concat(rows, ignore_index=True)

    return pd.DataFrame()


def optimal_accuracy_cases(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    frame = frame.copy()
    frame["display_family"] = frame["base_model"].map(_normal_model_family)
    frame["family_rank"] = frame["display_family"].map(MODEL_FAMILY_RANK).fillna(len(MODEL_FAMILY_ORDER)).astype(int)
    metric = "RMSE" if "RMSE" in frame.columns else "MAE"
    required = {"country", "display_family", metric}
    if not required.issubset(frame.columns):
        return frame
    sort_cols = ["country", "display_family", metric]
    ascending = [True, True, metric != "R2"]
    return (
        frame.dropna(subset=[metric])
        .sort_values(sort_cols, ascending=ascending)
        .drop_duplicates(["country", "display_family"], keep="first")
        .sort_values(["country", "family_rank"])
        .reset_index(drop=True)
    )


def online_accuracy_cases(target: str) -> pd.DataFrame:
    accuracy = optimal_accuracy_cases(load_historical_accuracy(target))
    if accuracy.empty:
        return accuracy
    enabled_families = online_enabled_model_families(target)
    accuracy = accuracy[accuracy["display_family"].isin(enabled_families)].copy()
    return accuracy.sort_values(["country", "family_rank"]).reset_index(drop=True)


def online_forecast_accuracy(forecasts: pd.DataFrame) -> pd.DataFrame:
    if forecasts.empty:
        return pd.DataFrame()
    frame = forecasts.dropna(subset=["actual_mw", "forecast_mw"]).copy()
    if frame.empty:
        return pd.DataFrame()
    if {"model", "covariate_case"}.issubset(frame.columns):
        frame.loc[frame["model"].eq("ensemble_selected"), "covariate_case"] = "Selected configuration"
    if {"run_date", "zone", "target", "model", "horizon"}.issubset(frame.columns):
        complete = (
            frame.groupby(["run_date", "zone", "target", "model"])["horizon"]
            .nunique()
            .reset_index(name="realized_horizon_count")
        )
        complete = complete[complete["realized_horizon_count"].eq(complete["run_date"].map(forecast_horizon_hours))]
        frame = frame.merge(complete[["run_date", "zone", "target", "model"]], on=["run_date", "zone", "target", "model"], how="inner")
        if frame.empty:
            return pd.DataFrame()
        paired_parts = []
        for _, series in frame.groupby(["zone", "target"]):
            dates_by_model = [
                set(group["run_date"].astype(str))
                for _, group in series.groupby("model_label")
            ]
            common_dates = set.intersection(*dates_by_model) if dates_by_model else set()
            if common_dates:
                paired_parts.append(series[series["run_date"].astype(str).isin(common_dates)])
        if not paired_parts:
            return pd.DataFrame()
        frame = pd.concat(paired_parts, ignore_index=True)
    rows = []
    group_cols = ["zone", "model_label", "covariate_case"]
    for (country, model_label, case), group in frame.groupby(group_cols, dropna=False):
        actual = group["actual_mw"].to_numpy(dtype=float)
        forecast = group["forecast_mw"].to_numpy(dtype=float)
        error = forecast - actual
        ss_res = float(np.sum(error**2))
        ss_tot = float(np.sum((actual - actual.mean()) ** 2))
        rows.append(
            {
                "country": country,
                "display_model": model_label,
                "display_family": _normal_model_family(model_label),
                "case": case,
                "MAE": float(np.mean(np.abs(error))),
                "RMSE": float(np.sqrt(np.mean(error**2))),
                "R2": 1.0 - ss_res / ss_tot if ss_tot > 0 else np.nan,
                "n": int(len(group)),
            }
        )
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out["family_rank"] = out["display_family"].map(MODEL_FAMILY_RANK).fillna(len(MODEL_FAMILY_ORDER)).astype(int)
    return out.sort_values(["country", "family_rank"]).reset_index(drop=True)


def online_rmae_leaderboard(forecasts: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return paired rMAE results and a model-family leaderboard.

    rMAE is the model MAE divided by TSO MAE on the same fully realized runs.
    Each zone-target comparison uses only run dates shared by every displayed
    model family for that series.
    """
    if forecasts.empty:
        return pd.DataFrame(), pd.DataFrame()
    frame = forecasts.dropna(subset=["actual_mw", "forecast_mw"]).copy()
    required = {"run_date", "zone", "target", "model", "model_label", "horizon"}
    if frame.empty or not required.issubset(frame.columns):
        return pd.DataFrame(), pd.DataFrame()
    frame["display_family"] = frame["model_label"].map(_normal_model_family)
    group_cols = ["run_date", "zone", "target", "model", "display_family"]
    complete = (
        frame.groupby(group_cols)["horizon"]
        .nunique()
        .reset_index(name="realized_hours")
    )
    complete = complete[complete["realized_hours"].eq(complete["run_date"].map(forecast_horizon_hours))]
    frame = frame.merge(complete[group_cols], on=group_cols, how="inner")
    if frame.empty:
        return pd.DataFrame(), pd.DataFrame()

    rows: list[dict[str, object]] = []
    for (zone, target), series in frame.groupby(["zone", "target"]):
        dates_by_family = {
            family: set(group["run_date"].astype(str))
            for family, group in series.groupby("display_family")
        }
        if "TSO forecast" not in dates_by_family or len(dates_by_family) < 2:
            continue
        common_dates = set.intersection(*dates_by_family.values())
        if not common_dates:
            continue
        paired = series[series["run_date"].astype(str).isin(common_dates)].copy()
        paired["absolute_error"] = (paired["forecast_mw"] - paired["actual_mw"]).abs()
        family_errors = paired.groupby("display_family", as_index=False).agg(
            MAE=("absolute_error", "mean"),
            observations=("absolute_error", "size"),
            test_runs=("run_date", "nunique"),
        )
        tso = family_errors[family_errors["display_family"].eq("TSO forecast")]
        if tso.empty or float(tso.iloc[0]["MAE"]) <= 0:
            continue
        tso_mae = float(tso.iloc[0]["MAE"])
        series_label = f"{zone} · {target.replace('_', ' ').title()}"
        for result in family_errors.itertuples(index=False):
            rows.append(
                {
                    "zone": zone,
                    "target": target,
                    "series": series_label,
                    "display_family": result.display_family,
                    "rMAE": float(result.MAE / tso_mae),
                    "MAE": float(result.MAE),
                    "TSO_MAE": tso_mae,
                    "observations": int(result.observations),
                    "test_runs": int(result.test_runs),
                }
            )
    detail = pd.DataFrame(rows)
    if detail.empty:
        return detail, pd.DataFrame()
    return detail, summarize_rmae(detail)


def online_win_rate_by_zone(forecasts: pd.DataFrame) -> pd.DataFrame:
    """Compare each model family with TSO on matched, fully realized daily runs."""
    if forecasts.empty:
        return pd.DataFrame()
    frame = forecasts.dropna(subset=["actual_mw", "forecast_mw"]).copy()
    required = {"run_date", "zone", "target", "model", "model_label", "horizon"}
    if frame.empty or not required.issubset(frame.columns):
        return pd.DataFrame()

    frame["display_family"] = frame["model_label"].map(_normal_model_family)
    complete_keys = ["run_date", "zone", "target", "model", "display_family"]
    complete = frame.groupby(complete_keys)["horizon"].nunique().reset_index(name="realized_hours")
    complete = complete[complete["realized_hours"].eq(complete["run_date"].map(forecast_horizon_hours))]
    frame = frame.merge(complete[complete_keys], on=complete_keys, how="inner")
    if frame.empty:
        return pd.DataFrame()

    frame["absolute_error"] = (frame["forecast_mw"] - frame["actual_mw"]).abs()
    run_errors = (
        frame.groupby(["run_date", "zone", "target", "display_family"], as_index=False)
        .agg(run_MAE=("absolute_error", "mean"))
    )
    tso = (
        run_errors[run_errors["display_family"].eq("TSO forecast")]
        .drop(columns="display_family")
        .rename(columns={"run_MAE": "TSO_run_MAE"})
    )
    paired = run_errors[~run_errors["display_family"].eq("TSO forecast")].merge(
        tso,
        on=["run_date", "zone", "target"],
        how="inner",
    )
    if paired.empty:
        return pd.DataFrame()

    tied = np.isclose(paired["run_MAE"], paired["TSO_run_MAE"], rtol=1e-9, atol=1e-9)
    paired["win_score"] = paired["run_MAE"].lt(paired["TSO_run_MAE"]).astype(float)
    paired.loc[tied, "win_score"] = 0.5
    result = (
        paired.groupby(["zone", "target", "display_family"], as_index=False)
        .agg(win_score=("win_score", "sum"), compared_runs=("run_date", "nunique"))
    )
    result["win_rate"] = 100 * result["win_score"] / result["compared_runs"]
    result["family_rank"] = (
        result["display_family"].map(MODEL_FAMILY_RANK).fillna(len(MODEL_FAMILY_ORDER)).astype(int)
    )
    return result.sort_values(["target", "zone", "family_rank"]).reset_index(drop=True)


def summarize_rmae(detail: pd.DataFrame) -> pd.DataFrame:
    if detail.empty:
        return pd.DataFrame()
    summary = (
        detail.groupby("display_family", as_index=False)
        .agg(
            mean_rMAE=("rMAE", "mean"),
            median_rMAE=("rMAE", "median"),
            series_covered=("series", "nunique"),
            total_test_runs=("test_runs", "sum"),
        )
    )
    wins = detail.assign(win=detail["rMAE"].lt(1.0)).groupby("display_family", as_index=False)["win"].sum()
    summary = summary.merge(wins.rename(columns={"win": "series_beating_tso"}), on="display_family")
    summary["rank"] = summary["mean_rMAE"].rank(method="min").astype(int)
    summary["family_rank"] = summary["display_family"].map(MODEL_FAMILY_RANK).fillna(len(MODEL_FAMILY_ORDER)).astype(int)
    return summary.sort_values(["rank", "family_rank"]).reset_index(drop=True)


def load_historical_forecasts(target: str) -> pd.DataFrame:
    if target == "load":
        path = TP_ROOT / "Load_forecast_new/load_forecast_outputs_daily_18utc_2024_2025_4p_weather/csv/selected_model_variant_forecasts.csv"
        if not path.exists():
            return pd.DataFrame()
        frame = pd.read_csv(path)
        frame = frame[frame["base_model"].isin(["Chronos2", "TSO Forecast", "Weekly Persistence"])].copy()
        return _standardize_history(
            frame,
            target=target,
            timestamp_col="Date",
            forecast_col="prediction",
            model_label_col="model",
            actual_col="y_true",
            cutoff_col="cutoff",
            family_col="base_model",
            case_col="case",
            context_hours=2208,
        )

    if target == "solar":
        folder = TP_ROOT / "Solar_forecast_tabpfn_new/solar_weather_tso_cov_outputs/csv"
        wanted = [
            ("Chronos2_Weather_TSOCov", "Chronos2 TSFM + weather + TSO"),
            ("TSO_Forecast", "TSO forecast"),
            ("Daily_Persistence", "Daily persistence"),
        ]
        frames = []
        for country in ["BE", "FR", "DE", "NL", "DK1", "DK2", "ES", "PT"]:
            for file_key, label in wanted:
                path = folder / f"{country}_Solar_{file_key}_results_eval.csv"
                if not path.exists():
                    continue
                part = pd.read_csv(path)
                part["model_label"] = label
                part["model_family"] = "Chronos2" if file_key.startswith("Chronos2") else file_key
                part["case"] = file_key
                frames.append(part)
        if not frames:
            return pd.DataFrame()
        frame = pd.concat(frames, ignore_index=True)
        return _standardize_history(
            frame,
            target=target,
            timestamp_col="timestamp",
            forecast_col="median",
            model_label_col="model_label",
            actual_col="y_true",
            cutoff_col="cutoff",
            family_col="model_family",
            case_col="case",
            context_hours=2208,
        )

    if target in {"wind_onshore", "wind_offshore"}:
        name = "onshore" if target == "wind_onshore" else "offshore"
        path = TP_ROOT / f"Wind_forecast_new/outputs/latest_selected_wind_comparisons/{name}_five_case_eval_df.csv"
        if not path.exists():
            return pd.DataFrame()
        frame = pd.read_csv(path)
        keep = frame["model_family"].isin(["Chronos2", "TSO", "Daily_Persistence"])
        frame = frame[keep].copy()
        return _standardize_history(
            frame,
            target=target,
            timestamp_col="timestamp",
            forecast_col="median",
            model_label_col="model_label",
            actual_col="y_true",
            cutoff_col="cutoff",
            family_col="model_family",
            case_col="case",
            context_hours=2160,
        )

    return pd.DataFrame()


def _standardize_history(
    frame: pd.DataFrame,
    *,
    target: str,
    timestamp_col: str,
    forecast_col: str,
    model_label_col: str,
    actual_col: str,
    cutoff_col: str,
    family_col: str,
    case_col: str,
    context_hours: int,
) -> pd.DataFrame:
    out = pd.DataFrame(
        {
            "run_date": pd.to_datetime(frame[cutoff_col], utc=True).dt.date.astype(str),
            "run_at": pd.to_datetime(frame[cutoff_col], utc=True),
            "zone": frame["country"],
            "target": target,
            "model": frame[model_label_col].astype(str).str.lower().str.replace(" ", "_", regex=False),
            "model_label": frame[model_label_col],
            "model_family": frame[family_col],
            "covariate_case": frame[case_col].fillna("-").astype(str),
            "context_hours": context_hours,
            "timestamp": pd.to_datetime(frame[timestamp_col], utc=True),
            "forecast_mw": pd.to_numeric(frame[forecast_col], errors="coerce"),
            "actual_mw": pd.to_numeric(frame[actual_col], errors="coerce"),
        }
    )
    out["horizon"] = ((out["timestamp"] - pd.to_datetime(frame[cutoff_col], utc=True)).dt.total_seconds() / 3600).round().astype("Int64")
    return out.dropna(subset=["forecast_mw", "actual_mw"])


def latest_forecast_slice(forecasts: pd.DataFrame, target: str, countries: list[str]) -> pd.DataFrame:
    frame = valid_online_forecasts(forecasts)
    frame = frame[(frame["target"] == target) & (frame["zone"].isin(countries))].copy()
    if frame.empty:
        return frame
    latest_run = frame["run_date"].max()
    return frame[frame["run_date"] == latest_run].copy()


def valid_online_forecasts(forecasts: pd.DataFrame, *, include_reconstructions: bool = False) -> pd.DataFrame:
    if forecasts.empty:
        return forecasts.copy()
    frame = forecasts.copy()
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    frame["run_date"] = frame["run_date"].astype(str)
    frame = frame[frame["run_date"].le(latest_complete_run_date().isoformat())].copy()
    if "source" in frame.columns:
        allowed = {"online", "historical_mock_ensemble", "historical_mock_replay", "historical_mock_realized"}
        if include_reconstructions:
            allowed.add("retrospective_weather_reconstruction")
        frame = frame[frame["source"].isin(allowed)].copy()
    frame["context_hours"] = pd.to_numeric(frame.get("context_hours", 0), errors="coerce").fillna(0).astype(int)
    if "context_end" in frame.columns:
        frame["context_end"] = pd.to_datetime(frame["context_end"], utc=True, errors="coerce")
    enabled = model_registry()
    enabled_pairs = {
        (model_key, target)
        for model_key, config in enabled.items()
        if config.get("enabled", False)
        for target in config.get("targets", [])
    }
    if enabled_pairs and {"model", "target"}.issubset(frame.columns):
        pairs = pd.MultiIndex.from_frame(frame[['model','target']])
        frame = frame[pairs.isin(enabled_pairs)].copy()
    frame = frame[frame["context_hours"].eq(ONLINE_CONTEXT_HOURS)].copy()
    if frame.empty:
        return frame
    group_cols = ["run_date", "zone", "target", "model"]
    frame = frame.sort_values(group_cols + ["timestamp"]).drop_duplicates(group_cols + ["timestamp"], keep="last")
    if "context_end" in frame.columns:
        coverage = (
            frame.groupby(group_cols, as_index=False)
            .agg(first_delivery=("timestamp", "min"), context_end=("context_end", "max"))
        )
        coverage = coverage[coverage["context_end"].eq(coverage["first_delivery"] - pd.Timedelta(hours=1))]
        frame = frame.merge(coverage[group_cols], on=group_cols, how="inner")
        if frame.empty:
            return frame
    # A run must contain the exact hourly delivery grid, not merely a fixed number of rows.
    cutoffs = {
        value: brussels_cutoff_timestamp(pd.Timestamp(value).date())
        for value in frame["run_date"].unique()
    }
    offsets = (frame["timestamp"] - frame["run_date"].map(cutoffs)) / pd.Timedelta(hours=1)
    frame["horizon"] = offsets
    horizons = {day:forecast_horizon_hours(day) for day in cutoffs}
    expected_hours = frame["run_date"].map(horizons)
    correct_grid = offsets.ge(0) & offsets.lt(expected_hours) & offsets.mod(1).eq(0)
    correct_grid &= np.isfinite(pd.to_numeric(frame["forecast_mw"], errors="coerce"))
    valid_groups = correct_grid.groupby([frame[column] for column in group_cols]).transform("all")
    frame = frame[valid_groups].copy()
    complete = (
        frame.groupby(group_cols)["horizon"]
        .nunique()
        .reset_index(name="horizon_count")
    )
    complete = complete[complete["horizon_count"].eq(complete["run_date"].map(horizons))]
    if complete.empty:
        return frame.iloc[0:0].copy()
    return frame.merge(complete[group_cols], on=group_cols, how="inner")


def filter_last_n_days(frame: pd.DataFrame, n_days: int) -> pd.DataFrame:
    if frame.empty:
        return frame
    end = frame["timestamp"].max()
    start = end - pd.Timedelta(days=n_days)
    return frame[frame["timestamp"].between(start, end)].copy()


def missing_forecast_periods(frame: pd.DataFrame) -> list[tuple[pd.Timestamp, pd.Timestamp, int]]:
    """Internal missing hours for one hourly series; ends are exclusive.

    Observation-only rows do not prove forecast availability. UTC avoids
    treating the repeated or skipped Brussels hour at DST as an outage.
    """
    if frame.empty:
        return []
    timestamps = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    available = pd.to_numeric(frame["forecast_mw"], errors="coerce")
    times = pd.DatetimeIndex(timestamps[np.isfinite(available)]).dropna().unique().sort_values()
    periods = []
    for previous, following in zip(times[:-1], times[1:]):
        start = previous + pd.Timedelta(hours=1)
        if following > start:
            hours = len(pd.date_range(start, following, freq="h", inclusive="left"))
            periods.append((start, following, hours))
    return periods
