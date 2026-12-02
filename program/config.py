from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATA_FILE = PROJECT_ROOT / "data" / "MetroPT3(AirCompressor).csv"
DB_FILE = PROJECT_ROOT / "db_table" / "metropt_demo.sqlite3"
SCHEMA_FILE = PROJECT_ROOT / "db_table" / "schema.sql"
HTML_DIR = PROJECT_ROOT / "html"
GRAPHDB_REPOSITORY = "http://127.0.0.1:7200/repositories/metropt3"
INSPECTION_CHANNELS = ("TP2", "Motor_current", "Oil_temperature", "DV_pressure")

# The dashboard starts with 24 hours of history and then streams every
# remaining source row. MetroPT-3 records are approximately ten seconds apart.
HISTORY_START = "2020-05-29 08:50:00"
REPLAY_START = "2020-05-30 08:50:00"
REPLAY_END = "2020-09-01 03:59:50"
# Sixty ten-second source intervals (ten simulated minutes) take about
# one hundred wall-clock seconds during the on-site demonstration.
REPLAY_DELAY_SECONDS = 1.67

SERVER_HOST = "127.0.0.1"
SERVER_PORT = 8000

