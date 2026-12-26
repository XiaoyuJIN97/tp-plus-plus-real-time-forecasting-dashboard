"""Streamlit entry point. UI revision: 2026-12-07, daily snapshot publication recovery."""
# Published dashboard data: 126bcf9e1b078b6eed0d445f482f5213d54173a9e57fd1beeeeb78468730f694

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rt_forecast_dashboard.ui.layout import render_app


render_app()
