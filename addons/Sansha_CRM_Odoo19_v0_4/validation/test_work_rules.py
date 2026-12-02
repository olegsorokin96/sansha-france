import importlib.util
from pathlib import Path
from datetime import date
import unittest
ROOT=Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists(): MOD=ROOT/'odoo_addons/sansha_sales_development'
spec=importlib.util.spec_from_file_location('work_core',MOD/'work_core.py')
core=importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)

class WorkQueueTests(unittest.TestCase):
    def test_deadline_boundaries(self):
        today=date(2026,12,2)
        for deadline, expected in [(date(2026,12,1),'overdue'),(today,'today'),(date(2026,12,9),'week'),(date(2026,12,10),'later')]:
            with self.subTest(deadline=deadline): self.assertEqual(core.queue_state(today,[deadline]),expected)
    def test_no_activity_is_missing_even_if_no_answer_logged(self):
        self.assertEqual(core.queue_state(date(2026,12,2),[]),'missing')
    def test_earliest_activity_controls_work_queue(self):
        self.assertEqual(core.queue_state(date(2026,12,2),[date(2026,12,8),date(2026,12,1)]),'overdue')
    def test_closed_work_does_not_count_as_overdue(self):
        self.assertEqual(core.queue_state(date(2026,12,2),[date(2026,1,1)],True),'closed')
    def test_priority_is_explainable(self):
        score,reasons=core.priority_score(5000,5000,date(2026,1,1),date(2026,12,2),True,True)
        self.assertEqual(score,90)
        self.assertEqual(len(reasons),3)
    def test_no_history_is_not_treated_as_an_old_order(self):
        self.assertEqual(core.priority_score(0,5000,None,date(2026,12,2),False,True),(0,[]))
    def test_zero_threshold_disables_value_bonus(self):
        self.assertEqual(core.priority_score(20000,0,None,date(2026,12,2),False,False),(0,[]))
