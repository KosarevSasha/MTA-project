CREATE TRIGGER event_conflict_history_no_replace
BEFORE INSERT ON event_conflict_history
WHEN EXISTS (
    SELECT 1 FROM event_conflict_history WHERE history_id = NEW.history_id
)
BEGIN
    SELECT RAISE(ABORT, 'Conflict history is append-only');
END;
