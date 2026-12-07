"""Fixed, versioned selection catalog; no caller-provided pytest arguments."""
TARGETS = {
    "EVENT_IDENTIFIERS": ("tests/test_event_identifiers.py",),
    "EVENT_NORMALIZER": ("tests/test_event_normalizer.py", "tests/test_event_normalizer_v2.py"),
    "SALE_SESSIONS": ("tests/test_sale_session_conflicts.py",),
    "CONFLICTS": ("tests/test_conflicts.py",),
    "CONCURRENT_CONFLICTS": (
        "tests/test_conflicts.py::test_concurrent_registration",
        "tests/test_conflicts.py::test_concurrent_review",
    ),
    "CONCURRENT_SALES": (
        "tests/test_sale_session_conflicts.py::test_concurrent_distinct_events_same_session",
        "tests/test_sale_session_conflicts.py::test_concurrent_identical_sale",
        "tests/test_sale_session_conflicts.py::test_concurrent_sales_different_devices",
    ),
    "MIGRATION_SUITE": ("tests/test_migrations.py", "tests/test_migration_failures.py"),
}
QUICK_TARGETS = ("EVENT_IDENTIFIERS", "EVENT_NORMALIZER", "SALE_SESSIONS", "CONFLICTS")
CONCURRENCY_TARGETS = ("CONCURRENT_CONFLICTS", "CONCURRENT_SALES")


def selection(job):
    key = job.get("test_set")
    if key is None:
        if "repetitions" in job:
            raise ValueError("repetitions require an approved test set")
        return (), 1
    if not isinstance(key, str) or key not in TARGETS:
        raise ValueError("unknown test set")
    count = job.get("repetitions", 1)
    if type(count) is not int or not 1 <= count <= 100:
        raise ValueError("invalid repeat count")
    if key not in CONCURRENCY_TARGETS and count != 1:
        raise ValueError("only concurrency sets support repeats")
    return TARGETS[key], count


def xml_names(job):
    _, count = selection(job)
    return ["pytest.xml"] if count == 1 else [f"pytest-{i:03d}.xml" for i in range(1,count+1)]
