import importlib.util
from pathlib import Path
from datetime import date,timedelta
from email.message import EmailMessage
import unittest
ROOT=Path(__file__).resolve().parents[1]
MOD=ROOT/'sansha_sales_development'
if not MOD.exists(): MOD=ROOT/'odoo_addons/sansha_sales_development'
spec=importlib.util.spec_from_file_location('sales_core',MOD/'sales_core.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)

class CadenceTests(unittest.TestCase):
    def test_new_customer_has_no_false_risk(self):
        self.assertEqual(core.cadence_health([],date(2026,12,2))['state'],'insufficient')
    def test_four_distinct_days_are_required(self):
        self.assertEqual(core.cadence_health([date(2026,1,1)]*6,date(2026,12,2))['state'],'insufficient')
    def test_usual_interval_and_risk(self):
        dates=[date(2026,1,1)+timedelta(days=30*i) for i in range(4)]
        value=core.cadence_health(dates,dates[-1]+timedelta(days=45))
        self.assertEqual(value['interval'],30)
        self.assertEqual(value['state'],'risk')
        self.assertEqual(value['expected'],dates[-1]+timedelta(days=30))
    def test_before_expected_is_healthy(self):
        dates=[date(2026,1,1)+timedelta(days=30*i) for i in range(4)]
        self.assertEqual(core.cadence_health(dates,dates[-1]+timedelta(days=29))['state'],'healthy')
    def test_expected_day_is_watch(self):
        dates=[date(2026,1,1)+timedelta(days=30*i) for i in range(4)]
        self.assertEqual(core.cadence_health(dates,dates[-1]+timedelta(days=30))['state'],'watch')
    def test_future_orders_ignored(self):
        today=date(2026,12,2)
        self.assertEqual(core.cadence_health([today+timedelta(days=i) for i in range(1,5)],today)['state'],'insufficient')
    def test_input_order_does_not_change_result(self):
        days=[date(2026,1,1)+timedelta(days=20*i) for i in range(5)]
        self.assertEqual(core.cadence_health(days,date(2026,8,1)),core.cadence_health(list(reversed(days)),date(2026,8,1)))
    def test_latest_intervals_are_used(self):
        days=[date(2020,1,1)]+[date(2026,1,1)+timedelta(days=20*i) for i in range(7)]
        self.assertEqual(core.cadence_health(days,date(2026,8,1))['interval'],20)

class RecommendationTests(unittest.TestCase):
    def test_insufficient_cohort_returns_nothing(self):
        self.assertEqual(core.recommend_categories([{'tights'}]*4,set()),[])
    def test_minimum_support(self):
        peers=[{'tights'},{'tights'},{'tights'},{'shoes'},{'shoes'}]
        self.assertEqual(core.recommend_categories(peers,set()),[('tights',3,5)])
    def test_purchase_history_excludes_already_owned_categories(self):
        self.assertEqual(core.recommend_categories([{'tights'}]*6,{'tights'}),[])
    def test_orders_do_not_weight_a_peer_more_than_once(self):
        peers=[['tights']*20,[],[],[],[]]
        self.assertEqual(core.recommend_categories(peers,set()),[])
    def test_share_threshold(self):
        self.assertEqual(core.recommend_categories([{'tights'}]*3+[set()]*7,set()),[])
    def test_stable_ranking_and_limit(self):
        result=core.recommend_categories([{'b','a','c','d','e','f'}]*5,set())
        self.assertEqual([r[0] for r in result],['a','b','c','d','e'])
    def test_empty_peer_categories_not_lost_from_denominator(self):
        result=core.recommend_categories([{'tights'}]*3+[set()]*2,set())
        self.assertEqual(result,[('tights',3,5)])

class MailRulesTests(unittest.TestCase):
    def test_normal_email_is_not_automatic(self):
        self.assertFalse(core.is_automatic_mail(EmailMessage()))
    def test_auto_submitted_reply(self):
        message=EmailMessage();message['Auto-Submitted']='auto-replied'
        self.assertTrue(core.is_automatic_mail(message))
    def test_auto_submitted_no_is_human(self):
        message=EmailMessage();message['Auto-Submitted']='no'
        self.assertFalse(core.is_automatic_mail(message))
    def test_bulk_and_autoresponder_headers(self):
        for name,value in [('Precedence','bulk'),('Precedence','list'),('X-Autoreply','yes'),('X-Autorespond','yes')]:
            with self.subTest(header=name):
                message=EmailMessage();message[name]=value
                self.assertTrue(core.is_automatic_mail(message))
    def test_bounce_multipart_report(self):
        message=EmailMessage();message.set_type('multipart/report')
        self.assertTrue(core.is_automatic_mail(message))
    def test_email_display_name_and_case(self):
        self.assertEqual(core.normalize_email('Customer <HELLO@EXAMPLE.COM>'),'hello@example.com')
    def test_missing_address_is_not_a_known_sender(self):
        self.assertEqual(core.normalize_email(''), '')
        self.assertEqual(core.normalize_email('not-an-email'), '')
