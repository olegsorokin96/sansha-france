"""Native Odoo 19 tests. Require PostgreSQL; not replaced by static validation."""
from datetime import timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime,timezone
from odoo import fields
from odoo.exceptions import AccessError,UserError,ValidationError
from odoo.tests import tagged
from .test_campaign import TestCampaign


@tagged('post_install','-at_install','sansha_sales_development')
class TestSalesTools(TestCampaign):
    def entry(self):
        campaign=self.campaign()
        campaign.action_generate()
        return campaign.opportunity_ids.filtered(lambda r:r.account_key=='code:W-SD-001')

    def offer(self,entry):
        return self.env['sansha.crm.offer'].with_user(self.employee).create({
            'name':'Duval proposal','opportunity_id':entry.id,'recipient_id':self.p1.id,
            'proposal':'Please review this offer.','followup_days':7})

    def test_company_customer_contact_scope(self):
        entry=self.entry()
        child=self.env['res.partner'].create({'name':'Buyer','parent_id':self.p2.id,'email':'buyer@example.invalid'})
        person=self.env['sansha.crm.person'].with_user(self.employee).create({
            'name':'Assortment buyer','opportunity_id':entry.id,'contact_id':child.id,'role':'buyer'})
        entry.with_user(self.employee).write({'primary_person_id':person.id})
        self.assertEqual(entry.primary_person_id.contact_id,child)
        with self.assertRaises(ValidationError):
            self.env['sansha.crm.person'].with_user(self.employee).create({
                'name':'Wrong organization','opportunity_id':entry.id,'contact_id':self.p3.id})

    def test_offer_workflow_and_no_automatic_sending(self):
        entry=self.entry();offer=self.offer(entry)
        action=offer.action_compose()
        self.assertEqual(action['res_model'],'mail.compose.message')
        self.assertEqual(action['context']['default_res_ids'],entry.ids)
        self.assertEqual(offer.state,'draft')
        offer.action_mark_sent()
        self.assertEqual(offer.state,'waiting')
        self.assertTrue(offer.activity_ids)
        offer.action_reply_received()
        self.assertEqual(offer.state,'replied')
        self.assertFalse(offer.activity_ids.filtered('sd_managed'))

    def test_workflow_cannot_be_forged(self):
        entry=self.entry();offer=self.offer(entry)
        with self.assertRaises(AccessError):offer.write({'state':'ordered'})
        with self.assertRaises(AccessError):
            self.env['sansha.crm.offer'].with_user(self.employee).create({
                'name':'Forged','opportunity_id':entry.id,'recipient_id':self.p1.id,
                'proposal':'Invalid state injection','state':'waiting'})

    def test_known_human_reply_pauses_proposal(self):
        entry=self.entry();offer=self.offer(entry);offer.action_mark_sent()
        message=EmailMessage()
        message['Message-Id']='<sansha-crm-human-reply-test@example.invalid>'
        message['From']=self.p1.email
        message['To']=self.employee.email or 'employee@example.invalid'
        message['Date']=format_datetime(datetime.now(timezone.utc))
        message['Subject']='Re: Duval proposal'
        message.set_content('Interested. Please send sizes.')
        self.env['mail.thread'].with_user(self.manager).message_process(
            entry._name,message.as_bytes(),thread_id=entry.id)
        self.assertEqual(offer.state,'replied')
        self.assertTrue(offer.reply_message_id)
        self.assertFalse(offer.activity_ids.filtered('sd_managed'))

    def test_automatic_reply_keeps_reminder(self):
        entry=self.entry();offer=self.offer(entry);offer.action_mark_sent()
        message=EmailMessage()
        message['Message-Id']='<sansha-crm-auto-reply-test@example.invalid>'
        message['From']=self.p1.email
        message['To']=self.employee.email or 'employee@example.invalid'
        message['Auto-Submitted']='auto-replied'
        message['Subject']='Out of office'
        message.set_content('I am away.')
        self.env['mail.thread'].with_user(self.manager).message_process(
            entry._name,message.as_bytes(),thread_id=entry.id)
        self.assertEqual(offer.state,'waiting')
        self.assertTrue(offer.activity_ids)

    def test_unrelated_sender_does_not_stop_reminder(self):
        entry=self.entry();offer=self.offer(entry);offer.action_mark_sent()
        message=EmailMessage()
        message['Message-Id']='<sansha-crm-other-reply-test@example.invalid>'
        message['From']='unrelated@example.invalid'
        message['To']='employee@example.invalid'
        message.set_content('Not the customer.')
        self.env['mail.thread'].with_user(self.manager).message_process(entry._name,message.as_bytes(),thread_id=entry.id)
        self.assertEqual(offer.state,'waiting')

    def test_playbook_answers_are_required_and_preserved(self):
        entry=self.entry()
        playbook=self.env.ref('sansha_sales_development.playbook_duval')
        interview=self.env['sansha.crm.interview'].with_user(self.employee).create({
            'name':'Discovery call','opportunity_id':entry.id,'playbook_id':playbook.id})
        self.assertEqual(len(interview.answer_ids),len(playbook.question_ids))
        original=interview.answer_ids[0].question
        interview.answer_ids[0].question_id.with_user(self.manager).write({'name':'Changed prompt for new calls'})
        self.assertEqual(interview.answer_ids[0].question,original)
        with self.assertRaises(UserError):interview.action_complete()
        interview.answer_ids.filtered('required_answer').write({'answer':'Customer answer captured'})
        interview.action_complete()
        self.assertEqual(interview.completed_by,self.employee)
        with self.assertRaises(UserError):interview.answer_ids[:1].write({'answer':'Rewrite history'})

    def test_sample_lifecycle_does_not_create_stock_shipments(self):
        entry=self.entry()
        before=self.env['stock.picking'].search_count([])
        sample=self.env['sansha.crm.sample'].with_user(self.employee).create({
            'name':'Fitting pair','opportunity_id':entry.id,'recipient_id':self.p1.id,'product_id':self.tights.id})
        sample.action_mark_sent()
        self.assertEqual(sample.state,'sent')
        self.assertTrue(sample.feedback_due)
        self.assertEqual(self.env['stock.picking'].search_count([]),before)
        sample.action_mark_delivered()
        sample.write({'verdict':'fitting','feedback':'Need another size.'})
        sample.action_record_feedback()
        self.assertEqual(sample.state,'reviewed')
        self.assertFalse(sample.activity_ids.filtered('sd_managed'))

    def test_reassignment_and_deletion_keep_source_contact(self):
        entry=self.entry();offer=self.offer(entry);offer.action_mark_sent()
        child=self.env['res.partner'].create({'name':'Buyer','parent_id':self.p1.id})
        person=self.env['sansha.crm.person'].create({'name':'Buyer role','opportunity_id':entry.id,'contact_id':child.id})
        (entry.member_partner_ids | entry.partner_id).with_user(self.manager).write({'user_id':self.other_employee.id})
        self.assertEqual(offer.activity_ids.user_id,self.other_employee)
        self.assertEqual(person.user_id,self.other_employee)
        entry.campaign_id.unlink()
        self.assertFalse(offer.exists());self.assertFalse(person.exists())
        self.assertTrue(child.exists());self.assertTrue(self.p1.exists())

    def test_cadence_uses_historical_orders(self):
        today=fields.Date.context_today(self.env['res.partner'])
        for days in (180,150,120,90):
            self.sale(self.p1,self.other,dt=str(today-timedelta(days=days))+' 12:00:00')
        entry=self.entry()
        self.assertEqual(entry.health_state,'risk')
        self.assertEqual(entry.normal_order_interval,30)

    def test_recommendations_have_minimum_cohort(self):
        entry=self.entry()
        self.assertEqual(entry.recommendation_peer_count,0)
        self.assertIn('country and customer type',entry.recommendation_html)

    def test_other_employee_cannot_change_proposals(self):
        entry=self.entry();offer=self.offer(entry)
        with self.assertRaises(AccessError):offer.with_user(self.other_employee).action_mark_sent()

    def test_draft_recipient_and_native_composer_context(self):
        entry=self.entry()
        child=self.env['res.partner'].create({'name':'Email buyer','parent_id':self.p1.id,
            'email':'buyer@example.invalid'})
        self.employee.email='employee@example.invalid'
        entry.with_user(self.employee).write({'email_to':child.email})
        count=self.env['mail.mail'].search_count([])
        action=entry.with_user(self.employee).action_compose_email()
        context=action['context']
        self.assertEqual(action['res_model'],'mail.compose.message')
        self.assertEqual(context['default_res_ids'],entry.ids)
        self.assertEqual(context['allowed_company_ids'],[self.company.id])
        self.assertIn('employee@example.invalid',context['default_email_from'])
        self.assertEqual(entry._draft_recipient(),child)
        self.assertEqual(self.env['mail.mail'].search_count([]),count)
        entry.email_to='unrelated@example.invalid'
        with self.assertRaises(UserError):entry.action_compose_email()
