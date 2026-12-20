"""Streamlit entry point. UI revision: 2026-12-07, daily snapshot publication recovery."""
# Published dashboard data: 19e06063a06d018047ad59d842ec5bbdf967b5c641c4c396a5a23b89e28d73cb

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rt_forecast_dashboard.ui.layout import render_app


render_app()
