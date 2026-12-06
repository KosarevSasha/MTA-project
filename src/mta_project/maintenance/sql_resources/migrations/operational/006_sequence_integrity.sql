-- Preserve accepted v2 events and validate gap lifecycle changes.
CREATE TRIGGER events_v2_update_guard
BEFORE UPDATE ON events
WHEN OLD.api_version = 2 OR NEW.api_version = 2
BEGIN
    SELECT RAISE(ABORT, 'V2 event history is immutable');
END;

CREATE TRIGGER events_v2_delete_guard
BEFORE DELETE ON events
WHEN OLD.api_version = 2
BEGIN
    SELECT RAISE(ABORT, 'V2 event history is immutable');
END;

CREATE TRIGGER events_v2_replace_guard
BEFORE INSERT ON events
WHEN EXISTS (
    SELECT 1 FROM events e WHERE e.api_version = 2 AND
        (e.event_id = NEW.event_id OR
         (e.device_id = NEW.device_id AND e.event_seq = NEW.event_seq))
)
BEGIN
    SELECT RAISE(ABORT, 'V2 event history cannot be replaced');
END;

CREATE TRIGGER sequence_gap_initial_status
BEFORE INSERT ON event_sequence_gaps
WHEN NEW.status <> 'OPEN' OR EXISTS (
    SELECT 1 FROM events e WHERE e.device_id = NEW.device_id
        AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to
)
BEGIN
    SELECT RAISE(ABORT, 'New gap must be open and empty');
END;

CREATE TRIGGER sequence_gap_transition_guard
BEFORE UPDATE ON event_sequence_gaps
WHEN (OLD.status IN ('RECOVERED', 'RESOLVED') AND
      (NEW.status IS NOT OLD.status OR NEW.closed_at IS NOT OLD.closed_at
       OR NEW.closed_by IS NOT OLD.closed_by OR NEW.resolution_note IS NOT OLD.resolution_note))
    OR (OLD.status = 'PARTIAL' AND NEW.status = 'OPEN')
    OR (NEW.status = 'RESOLVED' AND OLD.status <> 'RESOLVED' AND
        (SELECT COUNT(*) FROM events e WHERE e.device_id = NEW.device_id
         AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to) = NEW.seq_to - NEW.seq_from + 1)
BEGIN
    SELECT RAISE(ABORT, 'Invalid gap status transition');
END;

CREATE TRIGGER sequence_gap_progress_guard
BEFORE UPDATE ON event_sequence_gaps
WHEN (NEW.status = 'OPEN' AND EXISTS (
        SELECT 1 FROM events e WHERE e.device_id = NEW.device_id
            AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to))
    OR (NEW.status = 'PARTIAL' AND (
        SELECT COUNT(*) FROM events e WHERE e.device_id = NEW.device_id
            AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to
        ) NOT BETWEEN 1 AND NEW.seq_to - NEW.seq_from)
    OR (NEW.status = 'RECOVERED' AND (
        SELECT COUNT(*) FROM events e WHERE e.device_id = NEW.device_id
            AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to
        ) <> NEW.seq_to - NEW.seq_from + 1)
BEGIN
    SELECT RAISE(ABORT, 'Gap status contradicts event history');
END;
