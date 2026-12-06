-- Add conflict registry without modifying existing data.
CREATE TABLE event_conflicts (
    conflict_id INTEGER PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    conflict_type TEXT NOT NULL CHECK (conflict_type IN (
        'EVENT_ID_CONFLICT', 'SESSION_CONFLICT', 'EVENT_SEQUENCE_CONFLICT'
    )),
    event_id TEXT NOT NULL CHECK (length(trim(event_id)) > 0),
    original_event_id TEXT NOT NULL REFERENCES events(event_id),
    session_id TEXT,
    original_payload TEXT NOT NULL CHECK (json_valid(original_payload) AND json_type(original_payload) = 'object'),
    incoming_payload TEXT NOT NULL CHECK (json_valid(incoming_payload) AND json_type(incoming_payload) = 'object'),
    conflict_hash TEXT NOT NULL CHECK (
        length(conflict_hash) = 64 AND conflict_hash NOT GLOB '*[^0-9a-f]*'
    ),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL CHECK (last_seen_at >= first_seen_at),
    occurrence_count INTEGER NOT NULL DEFAULT 1 CHECK (
        typeof(occurrence_count) = 'integer' AND occurrence_count >= 1
    ),
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'UNDER_REVIEW', 'RESOLVED')),
    resolved_at TEXT,
    resolved_by TEXT,
    resolution_note TEXT,
    CHECK (
        (status = 'RESOLVED' AND resolved_at IS NOT NULL
         AND resolved_by IS NOT NULL AND length(trim(resolved_by)) > 0
         AND resolved_by != 'SYSTEM'
         AND resolution_note IS NOT NULL AND length(trim(resolution_note)) > 0)
        OR
        (status != 'RESOLVED' AND resolved_at IS NULL
         AND resolved_by IS NULL AND resolution_note IS NULL)
    )
);

CREATE INDEX event_conflicts_hash ON event_conflicts (conflict_hash);
CREATE INDEX event_conflicts_device_status ON event_conflicts (device_id, status, last_seen_at DESC);
CREATE INDEX event_conflicts_original_event ON event_conflicts (original_event_id);

CREATE TABLE event_conflict_history (
    history_id INTEGER PRIMARY KEY,
    conflict_id INTEGER NOT NULL REFERENCES event_conflicts(conflict_id),
    old_status TEXT,
    new_status TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    changed_by TEXT NOT NULL CHECK (length(trim(changed_by)) > 0),
    comment TEXT,
    CHECK (
        (old_status IS NULL AND new_status = 'OPEN' AND changed_by = 'SYSTEM')
        OR (old_status IS NOT NULL AND (
            (old_status = 'OPEN' AND new_status = 'UNDER_REVIEW' AND changed_by != 'SYSTEM')
            OR (old_status = 'UNDER_REVIEW' AND new_status = 'RESOLVED'
                AND changed_by != 'SYSTEM' AND comment IS NOT NULL AND length(trim(comment)) > 0)
            OR (old_status = 'RESOLVED' AND new_status = 'OPEN' AND changed_by = 'SYSTEM')
        ))
    )
);

CREATE INDEX event_conflict_history_timeline ON event_conflict_history (conflict_id, history_id);

CREATE TRIGGER event_conflict_history_no_update
BEFORE UPDATE ON event_conflict_history
BEGIN
    SELECT RAISE(ABORT, 'Conflict history is append-only');
END;

CREATE TRIGGER event_conflict_history_no_delete
BEFORE DELETE ON event_conflict_history
BEGIN
    SELECT RAISE(ABORT, 'Conflict history is append-only');
END;
