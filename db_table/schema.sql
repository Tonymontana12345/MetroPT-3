PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS raw_sensor_data (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_row INTEGER NOT NULL,
    timestamp TEXT NOT NULL UNIQUE,
    TP2 REAL NOT NULL,
    TP3 REAL NOT NULL,
    H1 REAL NOT NULL,
    DV_pressure REAL NOT NULL,
    Reservoirs REAL NOT NULL,
    Oil_temperature REAL NOT NULL,
    Motor_current REAL NOT NULL,
    COMP REAL NOT NULL,
    DV_eletric REAL NOT NULL,
    Towers REAL NOT NULL,
    MPG REAL NOT NULL,
    LPS REAL NOT NULL,
    Pressure_switch REAL NOT NULL,
    Oil_level REAL NOT NULL,
    Caudal_impulses REAL NOT NULL,
    ingested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_raw_sensor_timestamp
    ON raw_sensor_data(timestamp);

CREATE TABLE IF NOT EXISTS simulation_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    status TEXT NOT NULL CHECK (status IN ('ready', 'running', 'paused', 'complete', 'error')),
    simulated_time TEXT NOT NULL,
    replay_start TEXT NOT NULL,
    replay_end TEXT NOT NULL,
    delay_seconds REAL NOT NULL,
    rows_replayed INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS model_registry (
    model_version TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    model_type TEXT NOT NULL,
    purpose TEXT NOT NULL,
    train_start TEXT NOT NULL,
    train_end TEXT NOT NULL,
    validation_start TEXT NOT NULL,
    validation_end TEXT NOT NULL,
    test_start TEXT NOT NULL,
    test_end TEXT NOT NULL,
    input_window TEXT NOT NULL,
    input_features TEXT NOT NULL,
    decision_principle TEXT NOT NULL,
    output_meaning TEXT NOT NULL,
    limitation TEXT NOT NULL,
    connection_status TEXT NOT NULL CHECK (connection_status IN ('planned', 'connected', 'disabled')),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- The following tables are intentionally prepared now so the anomaly model and
-- report generator can be added without changing the dashboard data contract.
CREATE TABLE IF NOT EXISTS analysis_jobs (
    run_id TEXT PRIMARY KEY,
    requested_at TEXT NOT NULL,
    as_of_time TEXT NOT NULL,
    range_start TEXT NOT NULL,
    range_end TEXT NOT NULL,
    model_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'complete', 'failed', 'not_connected')),
    progress INTEGER NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    stage TEXT NOT NULL,
    result_summary TEXT,
    FOREIGN KEY (model_version) REFERENCES model_registry(model_version)
);

CREATE TABLE IF NOT EXISTS anomaly_windows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    anomaly_score REAL,
    threshold REAL,
    is_anomaly INTEGER NOT NULL DEFAULT 0 CHECK (is_anomaly IN (0, 1)),
    FOREIGN KEY (run_id) REFERENCES analysis_jobs(run_id)
);

CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    severity TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    status TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES analysis_jobs(run_id)
);

CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    event_id TEXT,
    generated_at TEXT NOT NULL,
    report_json TEXT NOT NULL,
    validation_status TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES analysis_jobs(run_id),
    FOREIGN KEY (event_id) REFERENCES events(event_id)
);


-- A single chronological inspection of the replay; checkpoint and rows commit together.
CREATE TABLE IF NOT EXISTS inspection_checkpoint (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    history_ready INTEGER NOT NULL DEFAULT 0,
    phase TEXT NOT NULL DEFAULT 'importing',
    error TEXT,
    cursor TEXT NOT NULL DEFAULT '',
    processed INTEGER NOT NULL DEFAULT 0,
    context TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS inspection_readings (
    timestamp TEXT PRIMARY KEY REFERENCES raw_sensor_data(timestamp),
    samples INTEGER NOT NULL,
    cnn REAL,
    adjusted REAL,
    score_time TEXT,
    comp_check INTEGER NOT NULL,
    level TEXT
);

CREATE TABLE IF NOT EXISTS inspection_snapshots (
    as_of TEXT PRIMARY KEY,
    reading_time TEXT REFERENCES inspection_readings(timestamp),
    completed INTEGER NOT NULL DEFAULT 0
);

-- Missing row means that periodic inspection is off.
CREATE TABLE IF NOT EXISTS inspection_schedule (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    next_due TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scheduled_inspections (
    as_of TEXT PRIMARY KEY REFERENCES inspection_snapshots(as_of) ON DELETE CASCADE,
    period_start TEXT NOT NULL
);

-- A completed period's verdict is reused by the dashboard between inspections.
CREATE TABLE IF NOT EXISTS inspection_period_results (
    as_of TEXT PRIMARY KEY REFERENCES inspection_snapshots(as_of) ON DELETE CASCADE,
    period_level TEXT
);

-- Identity is independent of the inspection which first reported the signal.
CREATE TABLE IF NOT EXISTS inspection_events (
    event_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('score_above_threshold', 'comp_check')),
    start_time TEXT NOT NULL,
    end_time TEXT,
    closed_at TEXT,
    end_reason TEXT NOT NULL CHECK(end_reason IN ('ended','gap','last_observation')),
    updated_as_of TEXT NOT NULL,
    UNIQUE(kind, start_time)
);

-- Includes inspections with no events, so restart/backfill is idempotent.
CREATE TABLE IF NOT EXISTS inspection_event_batches (
    as_of TEXT PRIMARY KEY REFERENCES inspection_snapshots(as_of) ON DELETE CASCADE,
    reading_time TEXT,
    period_start TEXT NOT NULL,
    rule_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inspection_event_snapshots (
    as_of TEXT NOT NULL REFERENCES inspection_event_batches(as_of) ON DELETE CASCADE,
    event_id TEXT NOT NULL REFERENCES inspection_events(event_id),
    confirmed_until TEXT NOT NULL,
    duration_seconds INTEGER NOT NULL CHECK(duration_seconds >= 0),
    end_reason TEXT NOT NULL CHECK(end_reason IN ('ended','gap','last_observation')),
    PRIMARY KEY(as_of, event_id)
);
