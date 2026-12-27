"""Streamlit entry point. UI revision: 2026-12-07, daily snapshot publication recovery."""
# Published dashboard data: ea26c0a5c28f808a72225ef7091d72c8aae54f75f0c88926b91779b6cd7d9d07

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rt_forecast_dashboard.ui.layout import render_app


render_app()
