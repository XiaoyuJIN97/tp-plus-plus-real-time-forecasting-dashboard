"""Streamlit entry point. UI revision: 2026-12-07, daily snapshot publication recovery."""
# Published dashboard data: 4ba4b47c1e5f97f7fdc6d272ca4a8c284b6ef5766cbad6b7ce42ad864c49a12c

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rt_forecast_dashboard.ui.layout import render_app


render_app()
