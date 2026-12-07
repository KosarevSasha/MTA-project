import json
import unittest
from engineering.test_runner.request_manager import parse_request, RequestRejected


def valid():
    return dict(request_version=1, test_id="MTR-TEST-001", created_at="2026-12-07T06:00:00Z",
                description="Calibration", target_commit="a"*40, development_stage="E8",
                level="L4", profile="RELEASE", environments=["ubuntu-26.04","windows-2025"],
                schemas=[6,8], checks=["ruff","ty","pytest","wheel_smoke"],
                acceptance=dict(expected_tests=605,max_failures=0,max_errors=0,max_skipped=0),
                limits=dict(timeout_minutes=20,max_parallel_jobs=4))


class RequestTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(parse_request(json.dumps(valid())), valid())

    def test_minimum(self):
        r=valid()
        r["acceptance"]["min_tests"]=r["acceptance"].pop("expected_tests")
        self.assertEqual(parse_request(json.dumps(r)),r)

    def test_rejections(self):
        for key,value in [
            ("request_version",True), ("target_commit","main"), ("test_id","../x"),
            ("parent_test_id","MTR-TEST-001"), ("created_at","2026-02-30T00:00:00Z"),
            ("created_at","2026-12-07T06:00:00"), ("checks",["shell"]),
            ("checks",[{}]), ("environments",["self-hosted"]), ("schemas",[6,6]),
            ("schemas",[6.0]), ("limits",dict(timeout_minutes=21,max_parallel_jobs=4)),
            ("limits",dict(timeout_minutes=20,max_parallel_jobs=5)),
            ("acceptance",dict(expected_tests=605,max_failures=1,max_errors=0,max_skipped=0)),
            ("acceptance",dict(expected_tests=0,max_failures=0,max_errors=0,max_skipped=0)),
            ("command","echo forbidden"), ("profile",[]) ]:
            with self.subTest(key=key,value=value):
                r=valid()
                r[key]=value
                with self.assertRaises(RequestRejected):
                    parse_request(json.dumps(r))

    def test_bad_json(self):
        for raw in ("{", '{"a":1,"a":2}', '{"a":NaN}', "[]"):
            with self.subTest(raw=raw), self.assertRaises(RequestRejected):
                parse_request(raw)

    def test_no_pytest(self):
        r=valid()
        r.pop("schemas")
        r["checks"]=["ruff"]
        r["level"]="L1"
        r["profile"]="CUSTOM"
        r["environments"]=["ubuntu-26.04"]
        r["acceptance"]={}
        self.assertEqual(parse_request(json.dumps(r)),r)


if __name__ == "__main__":
    unittest.main()
