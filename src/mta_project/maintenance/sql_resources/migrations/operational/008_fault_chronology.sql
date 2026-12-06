-- mta: rebuild
CREATE TABLE device_errors_new (
    error_id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    error_code TEXT NOT NULL,
    occurred_at TEXT,
    cleared_at TEXT,
    set_event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    clear_event_id TEXT UNIQUE REFERENCES events(event_id),
    details TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(details)),
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'CLEARED')),
    CHECK ((status = 'ACTIVE' AND clear_event_id IS NULL AND cleared_at IS NULL)
        OR (status = 'CLEARED' AND clear_event_id IS NOT NULL)),
    -- Fixed-width UTC text sorts exactly to microseconds. Mixed historical
    -- formats are validated by the application and migration inspector.
    CHECK (occurred_at IS NULL OR cleared_at IS NULL
        OR occurred_at NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]Z'
        OR cleared_at NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]Z'
        OR cleared_at >= occurred_at)
);
INSERT INTO device_errors_new SELECT error_id,device_id,error_code,occurred_at,cleared_at,set_event_id,clear_event_id,details,status FROM device_errors;
INSERT INTO sqlite_sequence (name, seq)
SELECT 'device_errors_new', seq FROM sqlite_sequence WHERE name='device_errors'
AND NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name='device_errors_new');
UPDATE sqlite_sequence SET seq=MAX(seq, COALESCE((SELECT seq FROM sqlite_sequence WHERE name='device_errors'), seq))
WHERE name='device_errors_new';
DROP TABLE device_errors;
ALTER TABLE device_errors_new RENAME TO device_errors;
CREATE UNIQUE INDEX device_errors_one_active_per_code ON device_errors(device_id,error_code) WHERE status = 'ACTIVE';
CREATE INDEX device_errors_device_timeline ON device_errors(device_id,occurred_at DESC);
