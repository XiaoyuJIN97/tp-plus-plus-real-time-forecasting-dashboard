"""Streamlit entry point. UI revision: 2026-12-07, daily snapshot publication recovery."""
# Published dashboard data: 93c93771b3ed9a645032f33309205dfd2415026c7ebac21243ca3bdc4fc3b6e8

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rt_forecast_dashboard.ui.layout import render_app


render_app()
