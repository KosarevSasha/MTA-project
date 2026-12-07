import unittest
from engineering.test_runner.test_executor import execution_budget
class BudgetTests(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(execution_budget(20),1080)
    def test_short(self):
        self.assertEqual(execution_budget(1),40)
    def test_limits(self):
        for v in (0,21,True):
            with self.assertRaises(ValueError):
                execution_budget(v)
