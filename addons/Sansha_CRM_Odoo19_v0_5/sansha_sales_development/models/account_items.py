from datetime import timedelta
from odoo import api, Command, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from ..sales_core import normalize_email
from .work import followup_access
from .opportunity import MANAGER


class AccountItem(models.AbstractModel):
    _name = 'sansha.crm.account.item'
    _description = 'Customer Work Item Base'
    _inherit = ['mail.thread','mail.activity.mixin']
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    opportunity_id = fields.Many2one('sansha.crm.opportunity',required=True,ondelete='cascade',check_company=True,index=True)
    company_id = fields.Many2one(related='opportunity_id.company_id',store=True,index=True)
    partner_id = fields.Many2one(related='opportunity_id.partner_id')
    account_key = fields.Char(related='opportunity_id.account_key',store=True,index=True)
    user_id = fields.Many2one(related='opportunity_id.user_id',store=True,index=True)

    organization_partner_ids = fields.Many2many('res.partner',compute='_compute_organization')

    def _compute_organization(self):
        for rec in self:
            rec.organization_partner_ids=rec.opportunity_id._account_members() if rec.opportunity_id else self.env['res.partner']

    def _workflow_fields(self):
        return set()

    @api.model_create_multi
    def create(self,vals_list):
        protected = self._workflow_fields() | {'company_id','user_id','account_key','partner_id'}
        for vals in vals_list:
            record = self.env['sansha.crm.opportunity'].browse(vals.get('opportunity_id')).exists()
            followup_access(record)
            if record.campaign_id.state == 'closed':
                raise UserError(_('Create new work on an open campaign.'))
            if protected.intersection(vals):
                raise AccessError(_('Workflow and customer ownership fields are set by the system.'))
        return super().create(vals_list)

    def write(self,vals):
        if (self._workflow_fields() | {'opportunity_id','company_id','user_id','account_key','partner_id'}).intersection(vals):
            raise AccessError(_('Use workflow buttons; customer and ownership fields are fixed.'))
        for rec in self: followup_access(rec.opportunity_id)
        result = super().write(vals)
        return result

    def _set_workflow(self,vals):
        if set(vals)-self._workflow_fields():
            raise ValidationError(_('Invalid workflow update.'))
        for rec in self: followup_access(rec.opportunity_id)
        return super(AccountItem,self).write(vals)

    def _replace_reminder(self,deadline,summary):
        for rec in self:
            owned = rec.activity_ids.filtered('sd_managed')
            if not deadline or not rec.user_id or rec.opportunity_id.campaign_id.state == 'closed':
                owned.unlink()
                continue
            vals={'user_id':rec.user_id.id,'date_deadline':deadline,'summary':summary,'sd_managed':True}
            if owned:
                owned[:1].write(vals)
                owned[1:].unlink()
            else: rec.activity_schedule('mail.mail_activity_data_call',**vals)

    def unlink(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(_('Only a CRM manager can delete customer work items.'))
        self.check_access('unlink')
        self.activity_ids.unlink()
        self.env['ir.attachment'].search([('res_model','=',self._name),('res_id','in',self.ids)]).unlink()
        return super().unlink()


class Person(models.Model):
    _name = 'sansha.crm.person'
    _description = 'Organization Contact Role'
    _inherit = 'sansha.crm.account.item'

    contact_id = fields.Many2one('res.partner',required=True,ondelete='restrict',string='Person / Contact',check_company=True)
    role = fields.Selection([('buyer','Buyer'),('decision','Decision Maker'),('teacher','Teacher / Fitter'),
        ('costume','Costume Department'),('accounts','Accounts / Payment'),('other','Other')],required=True,default='buyer',tracking=True)
    job_title = fields.Char()
    influence = fields.Selection([('decision','Makes the decision'),('advisor','Advises'),('operational','Operational contact')],default='operational')
    email = fields.Char(related='contact_id.email')
    phone = fields.Char(related='contact_id.phone')
    note = fields.Text()

    @api.constrains('contact_id','opportunity_id')
    def _check_contact(self):
        for rec in self:
            if rec.contact_id.commercial_partner_id not in rec.opportunity_id._account_members():
                raise ValidationError(_('Choose a contact of this organization or one of its same-code duplicates.'))


class Offer(models.Model):
    _name = 'sansha.crm.offer'
    _description = 'Tracked Customer Proposal'
    _inherit = 'sansha.crm.account.item'
    _order = 'due_date, id desc'

    proposal = fields.Text(required=True,help='The exact proposal or quotation context, in the customer language.')
    recipient_id = fields.Many2one('res.partner',required=True,check_company=True)
    recipient_email = fields.Char(compute='_compute_recipient',store=True)
    quotation_id = fields.Many2one('sale.order',check_company=True,string='Linked Quotation / Order')
    followup_days = fields.Integer(default=7,required=True)
    state = fields.Selection([('draft','Draft'),('waiting','Awaiting Reply'),('replied','Reply Received'),
        ('ordered','Linked Order Confirmed'),('closed','Closed')],default='draft',required=True,readonly=True,tracking=True)
    sent_at = fields.Datetime(readonly=True,tracking=True)
    reply_at = fields.Datetime(readonly=True)
    due_date = fields.Date(readonly=True,tracking=True)
    reply_message_id = fields.Many2one('mail.message',readonly=True,ondelete='set null')

    def _workflow_fields(self):
        return {'state','sent_at','reply_at','due_date','reply_message_id'}

    @api.depends('recipient_id.email')
    def _compute_recipient(self):
        for rec in self: rec.recipient_email=normalize_email(rec.recipient_id.email)

    @api.constrains('recipient_id','quotation_id','followup_days','opportunity_id')
    def _check_offer(self):
        for rec in self:
            if rec.followup_days < 1: raise ValidationError(_('Follow-up days must be positive.'))
            if rec.recipient_id.commercial_partner_id not in rec.opportunity_id._account_members():
                raise ValidationError(_('The recipient must belong to this customer.'))
            if rec.quotation_id and rec.quotation_id not in rec.opportunity_id._account_orders():
                raise ValidationError(_('The quotation must belong to this customer and company.'))

    def write(self,vals):
        if {'recipient_id','proposal','quotation_id','followup_days'}.intersection(vals) and any(r.state!='draft' for r in self):
            raise UserError(_('Create a new proposal to change terms after it was sent.'))
        return super().write(vals)

    def action_compose(self):
        self.ensure_one()
        followup_access(self.opportunity_id)
        return self.opportunity_id._compose_customer_email(self.recipient_id,self.name,self.proposal)

    def action_mark_sent(self):
        for rec in self:
            followup_access(rec.opportunity_id)
            if rec.state not in ('draft','replied'):
                raise UserError(_('This proposal is already being followed up or is closed.'))
            if not rec.recipient_email or not rec.user_id:
                raise UserError(_('Assign an employee and a recipient with an email address.'))
            if rec.opportunity_id.campaign_id.state=='closed': raise UserError(_('This campaign is closed.'))
            rec._set_workflow({'state':'waiting','sent_at':fields.Datetime.now(),'reply_at':False,'reply_message_id':False,
                'due_date':fields.Date.context_today(rec)+timedelta(days=rec.followup_days)})
            rec.message_post(body=_('Proposal manually confirmed as sent to %s. Follow-up reminder scheduled; no automatic email sequence is sent.',rec.recipient_email),subtype_xmlid='mail.mt_note')
            rec._sync_reminder()
        return True

    def action_reply_received(self):
        for rec in self:
            if rec.state!='waiting': raise UserError(_('Only an awaiting proposal can be marked replied.'))
            rec._set_workflow({'state':'replied','reply_at':fields.Datetime.now(),'due_date':False})
            rec._sync_reminder()
        return True

    def _record_customer_reply(self,message):
        for rec in self.filtered(lambda r:r.state=='waiting'):
            # Called only by the native mail hook after sender/thread checks.
            if message.date < rec.sent_at: continue
            rec._set_workflow({'state':'replied','reply_at':message.date,'reply_message_id':message.id,'due_date':False})
            rec._sync_reminder()

    def action_close(self):
        self._set_workflow({'state':'closed','due_date':False})
        self._sync_reminder()
        return True

    def _sync_reminder(self):
        for rec in self:
            rec._replace_reminder(rec.due_date if rec.state=='waiting' else False,_('Follow up proposal: %s',rec.name))

    def _refresh_linked_order(self):
        for rec in self.filtered(lambda r:r.state in ('waiting','replied')):
            if rec.quotation_id.state=='cancel':
                rec._set_workflow({'state':'closed','due_date':False})
                rec.message_post(body=_('Linked quotation was cancelled; follow-up reminders stopped.'),subtype_xmlid='mail.mt_note')
            if rec.quotation_id and rec.quotation_id.state in ('sale','done') and rec.sent_at and rec.quotation_id.date_order>=rec.sent_at:
                rec._set_workflow({'state':'ordered','due_date':False})
            rec._sync_reminder()


class Sample(models.Model):
    _name = 'sansha.crm.sample'
    _description = 'Customer Sample Lifecycle'
    _inherit = 'sansha.crm.account.item'
    _order = 'feedback_due, id desc'

    product_id = fields.Many2one('product.product',required=True,check_company=True,string='Exact Variant')
    quantity = fields.Float(default=1,required=True)
    product_uom_id = fields.Many2one(related='product_id.uom_id')
    recipient_id = fields.Many2one('res.partner',required=True,check_company=True)
    picking_id = fields.Many2one('stock.picking',check_company=True,string='Linked Outgoing Delivery')
    tracking_reference = fields.Char()
    feedback_days = fields.Integer(default=7,required=True)
    state = fields.Selection([('draft','Planned'),('sent','Sent'),('delivered','Delivered / Awaiting Feedback'),
        ('reviewed','Feedback Recorded'),('cancelled','Cancelled')],default='draft',required=True,readonly=True,tracking=True)
    sent_at = fields.Datetime(readonly=True)
    delivered_at = fields.Datetime(readonly=True)
    feedback_due = fields.Date(readonly=True,tracking=True)
    feedback = fields.Text(tracking=True)
    verdict = fields.Selection([('positive','Positive'),('negative','Negative'),('fitting','Fitting / Size Follow-up'),('other','Other')],tracking=True)
    orders_after_sample_ids = fields.Many2many('sale.order',compute='_compute_orders',string='Orders After Sample')
    picking_status = fields.Selection(related='picking_id.state')
    warehouse_dispatch_at = fields.Datetime(related='picking_id.date_done',string='Warehouse Dispatch Completed At')

    def _workflow_fields(self):
        return {'state','sent_at','delivered_at','feedback_due'}

    @api.constrains('recipient_id','picking_id','quantity','feedback_days')
    def _check_sample(self):
        for rec in self:
            members=rec.opportunity_id._account_members()
            if rec.quantity<=0 or rec.feedback_days<1: raise ValidationError(_('Enter a positive quantity and feedback period.'))
            if rec.recipient_id.commercial_partner_id not in members:
                raise ValidationError(_('The sample recipient must belong to this customer.'))
            if rec.picking_id and (rec.picking_id.partner_id.commercial_partner_id not in members or rec.picking_id.picking_type_id.code!='outgoing'):
                raise ValidationError(_('Choose an outgoing delivery for this customer.'))
            if rec.picking_id and rec.product_id not in rec.picking_id.move_ids.product_id:
                raise ValidationError(_('The linked delivery must contain the selected sample variant.'))

    def write(self,vals):
        if {'product_id','quantity','recipient_id','picking_id'}.intersection(vals) and any(r.state!='draft' for r in self):
            raise UserError(_('Sample dispatch details are fixed after sending; create another sample for changes.'))
        return super().write(vals)

    def _compute_orders(self):
        for rec in self:
            rec.orders_after_sample_ids=rec.opportunity_id._account_orders().filtered(lambda o:o.state in ('sale','done') and rec.sent_at and o.date_order>=rec.sent_at)

    def action_mark_sent(self):
        for rec in self:
            if rec.state!='draft': raise UserError(_('Only a planned sample can be marked sent.'))
            if not rec.user_id: raise UserError(_('Assign an employee before sending a sample.'))
            rec._set_workflow({'state':'sent','sent_at':fields.Datetime.now(),
                'feedback_due':fields.Date.context_today(rec)+timedelta(days=rec.feedback_days)})
            rec._sync_reminder()
        return True

    def action_mark_delivered(self):
        for rec in self:
            if rec.state!='sent': raise UserError(_('Mark the sample sent before confirming delivery.'))
            rec._set_workflow({'state':'delivered','delivered_at':fields.Datetime.now(),
                'feedback_due':fields.Date.context_today(rec)+timedelta(days=rec.feedback_days)})
            rec._sync_reminder()
        return True

    def action_record_feedback(self):
        for rec in self:
            if rec.state not in ('sent','delivered') or not (rec.feedback or '').strip() or not rec.verdict:
                raise UserError(_('Enter the sample verdict and feedback after dispatch.'))
            rec._set_workflow({'state':'reviewed','feedback_due':False})
            rec._sync_reminder()
        return True

    def action_cancel(self):
        self._set_workflow({'state':'cancelled','feedback_due':False})
        self._sync_reminder()
        return True

    def _sync_reminder(self):
        for rec in self:
            rec._replace_reminder(rec.feedback_due if rec.state in ('sent','delivered') else False,
                _('Obtain sample delivery / fitting feedback: %s',rec.name))

    def _refresh_delivery(self):
        # A done outgoing stock transfer confirms warehouse dispatch, not the
        # customer's receipt. Never fabricate a delivery date from date_done.
        self._sync_reminder()


class Playbook(models.Model):
    _name = 'sansha.crm.playbook'
    _description = 'Conversation Playbook'
    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    introduction = fields.Text()
    question_ids = fields.One2many('sansha.crm.playbook.question','playbook_id',copy=True)


class Question(models.Model):
    _name = 'sansha.crm.playbook.question'
    _description = 'Conversation Playbook Question'
    _order = 'sequence,id'
    playbook_id = fields.Many2one('sansha.crm.playbook',required=True,ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True,string='Question')
    required_answer = fields.Boolean(default=False)


class Interview(models.Model):
    _name = 'sansha.crm.interview'
    _description = 'Customer Conversation Answers'
    _inherit = 'sansha.crm.account.item'
    _order = 'id desc'

    playbook_id = fields.Many2one('sansha.crm.playbook',required=True,ondelete='restrict')
    introduction = fields.Text(readonly=True)
    answer_ids = fields.One2many('sansha.crm.interview.answer','interview_id')
    state = fields.Selection([('open','In Progress'),('done','Completed')],default='open',required=True,readonly=True,tracking=True)
    completed_by = fields.Many2one('res.users',readonly=True)
    completed_at = fields.Datetime(readonly=True)

    def _workflow_fields(self):
        return {'state','completed_by','completed_at'}

    @api.model_create_multi
    def create(self,vals_list):
        for vals in vals_list:
            playbook=self.env['sansha.crm.playbook'].browse(vals.get('playbook_id')).exists()
            if not playbook or not playbook.active or not playbook.question_ids:
                raise UserError(_('Choose an active playbook with questions.'))
            if vals.get('answer_ids'): raise AccessError(_('Questions are copied from the playbook automatically.'))
            vals['introduction']=playbook.introduction
            vals['answer_ids']=[Command.create({'question_id':q.id}) for q in playbook.question_ids]
        return super().create(vals_list)

    def write(self,vals):
        if {'playbook_id','introduction'}.intersection(vals): raise AccessError(_('The conversation script is fixed after starting.'))
        if any(rec.state=='done' for rec in self) and {'name','answer_ids'}.intersection(vals):
            raise UserError(_('Completed conversations are preserved. Start another conversation for updates.'))
        return super().write(vals)

    def action_complete(self):
        for rec in self:
            if rec.state!='open': raise UserError(_('This conversation is already completed.'))
            if rec.answer_ids.filtered(lambda a:a.required_answer and not (a.answer or '').strip()):
                raise UserError(_('Answer all required questions before completing.'))
            rec._set_workflow({'state':'done','completed_by':self.env.uid,'completed_at':fields.Datetime.now()})
        return True


class Answer(models.Model):
    _name = 'sansha.crm.interview.answer'
    _description = 'Customer Conversation Answer'
    _order = 'sequence,id'
    interview_id = fields.Many2one('sansha.crm.interview',required=True,ondelete='cascade')
    company_id = fields.Many2one(related='interview_id.company_id',store=True,index=True)
    user_id = fields.Many2one(related='interview_id.user_id',store=True,index=True)
    question_id = fields.Many2one('sansha.crm.playbook.question',required=True,ondelete='restrict')
    sequence = fields.Integer(readonly=True)
    question = fields.Char(readonly=True)
    required_answer = fields.Boolean(readonly=True)
    answer = fields.Text()
    _question_unique = models.Constraint('UNIQUE(interview_id,question_id)','A question appears once in a conversation.')

    @api.model_create_multi
    def create(self,vals_list):
        for vals in vals_list:
            interview=self.env['sansha.crm.interview'].browse(vals.get('interview_id'))
            followup_access(interview.opportunity_id)
            question=self.env['sansha.crm.playbook.question'].browse(vals.get('question_id'))
            if interview.state!='open' or question.playbook_id!=interview.playbook_id:
                raise ValidationError(_('The question must belong to this open conversation playbook.'))
            vals.update(sequence=question.sequence,question=question.name,required_answer=question.required_answer)
        return super().create(vals_list)

    def write(self,vals):
        if set(vals)-{'answer'}: raise AccessError(_('Only the answer text can be changed.'))
        for rec in self:
            followup_access(rec.interview_id.opportunity_id)
            if rec.interview_id.state!='open': raise UserError(_('Completed answers are preserved.'))
        return super().write(vals)

    def unlink(self):
        if not self.env.user.has_group(MANAGER): raise AccessError(_('Only a manager can remove conversation answers.'))
        return super().unlink()
