import copy
import unittest
from test_request_manager import valid
from engineering.test_runner.request_manager import RequestRejected
from engineering.test_runner.test_planner import build_plan


class PlannerTests(unittest.TestCase):
    def test_release_matrix(self):
        plan = build_plan(valid(), "b"*40)
        self.assertEqual([(j["os"], j["http_schema"]) for j in plan["jobs"]],
                         [("ubuntu-26.04",6),("ubuntu-26.04",8),
                          ("windows-2025",6),("windows-2025",8)])
        self.assertEqual(len({j["job_id"] for j in plan["jobs"]}), 4)
        self.assertEqual(plan["target_commit"], "a"*40)
        self.assertEqual(plan["runner_commit"], "b"*40)
        self.assertTrue(all(j["python_version"]=="3.14.10" and j["uv_version"]=="0.13.13" for j in plan["jobs"]))

    def test_determinism(self):
        r = valid()
        p = build_plan(r, "b"*40)
        for k in ("environments","schemas","checks"):
            r[k].reverse()
        self.assertEqual(p, build_plan(r, "b"*40))

    def test_no_mutation(self):
        r = valid()
        original = copy.deepcopy(r)
        p = build_plan(r, "b"*40)
        p["jobs"][0]["acceptance"]["expected_tests"] = 1
        self.assertEqual(r, original)
        self.assertEqual(p["jobs"][1]["acceptance"]["expected_tests"],605)

    def test_parallel_limit(self):
        r = valid()
        r["limits"]["max_parallel_jobs"] = 2
        p = build_plan(r, "b"*40)
        self.assertEqual(len(p["jobs"]),4)
        self.assertEqual(p["max_parallel_jobs"],2)

    def test_regression(self):
        r = valid()
        r.update(level="L3", profile="REGRESSION", environments=["ubuntu-26.04"], checks=["pytest"])
        p = build_plan(r, "b"*40)
        self.assertEqual([j["http_schema"] for j in p["jobs"]],[6,8])
        self.assertEqual(p["jobs"][0]["checks"],["pytest"])

    def test_no_schema(self):
        r = valid()
        r.pop("schemas")
        r.update(level="L1",profile="CUSTOM",environments=["ubuntu-26.04"],checks=["ruff"],acceptance={})
        p = build_plan(r, "b"*40)
        self.assertEqual(len(p["jobs"]),1)
        self.assertIsNone(p["jobs"][0]["http_schema"])

    def test_minimum_unchanged(self):
        r = valid()
        r["acceptance"]["min_tests"] = r["acceptance"].pop("expected_tests")
        self.assertEqual(build_plan(r,"b"*40)["jobs"][0]["acceptance"],r["acceptance"])

    def test_invalid_runner(self):
        with self.assertRaises(RequestRejected):
            build_plan(valid(),"main")

    def test_invalid_request(self):
        r = valid()
        r["checks"] = ["shell"]
        with self.assertRaises(RequestRejected):
            build_plan(r,"b"*40)
