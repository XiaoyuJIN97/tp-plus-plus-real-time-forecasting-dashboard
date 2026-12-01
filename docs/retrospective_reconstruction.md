# Retrospective reconstruction

Use the manually dispatched **Retrospectively reconstruct missing forecasts** workflow for 1–7 historical issue dates. This is an explicit repair, never an automatic online fallback.

It runs the registered models on revised historical weather in the Open-Meteo merged archive. Actual and TSO inputs use available archived revisions; their original publication vintages are not certified. Context ends before each forecast origin. Required future weather hours must all exist; missing weather is not fabricated.

Original predictions take precedence. Outputs are saved under `data/reconstruction/`, with original weather archive commit and hashes of the input frames. Model predictions are recomputed, not interpolated across the gap. The ensemble uses the existing configured method with prior original forecast history; reconstructed errors cannot train its weights.

Display artifacts are `data/dashboard/retrospective_forecasts.parquet`, `retrospective_conformal.parquet`, and `retrospective_status.json`. Probabilistic plots retain the dashed orange forecast and retrospective legend label, without explanatory notice banners. Bands use the existing rolling calibration from prior completed original history only; they are indicative when historical weather proxies replace issue-time weather.

Original forecast CSVs and genuine online forecast/calibration/leaderboard artifacts are not overwritten. Reconstruction rows are excluded by default from `valid_online_forecasts`; only the plot loaders explicitly include them. Regular artifact builds refresh the retrospective display observations separately.
