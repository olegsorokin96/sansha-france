from datetime import timedelta
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from ..models.work import RESULTS, REASONS, followup_access
from ..work_core import RESULT_DAYS


class ContactWizard(models.TransientModel):
    _name = 'sansha.crm.contact.wizard'
    _description = 'Record Contact and Next Step'

    opportunity_id = fields.Many2one('sansha.crm.opportunity', required=True, readonly=True)
    warning = fields.Char(related='opportunity_id.recent_contact_warning')
    channel = fields.Selection([('call', 'Phone Call'), ('email', 'Email'), ('meeting', 'Meeting'), ('other', 'Other')], default='call', required=True)
    outcome = fields.Selection(RESULTS, required=True, default='other')
    refusal_reason = fields.Selection(REASONS)
    note = fields.Text(required=True)
    schedule_next = fields.Boolean(default=True)
    next_date = fields.Date(default=lambda self: fields.Date.context_today(self) + timedelta(days=7))
    next_type_id = fields.Many2one('mail.activity.type', required=True, default=lambda self: self.env.ref('mail.mail_activity_data_call'),
        domain="['|', ('res_model', '=', False), ('res_model', '=', 'sansha.crm.opportunity')]")
    complete_activity_ids = fields.Many2many('mail.activity', string='Activities Completed by This Contact')

    @api.onchange('outcome', 'opportunity_id')
    def _onchange_outcome(self):
        policy = self.opportunity_id.campaign_id
        days = {'no_answer': policy.no_answer_days, 'interested': policy.interested_days,
                'catalog': policy.catalogue_days}.get(self.outcome, RESULT_DAYS.get(self.outcome, 7))
        self.schedule_next = self.outcome != 'declined'
        self.next_date = fields.Date.context_today(self) + timedelta(days=days)
        self.next_type_id = self.env.ref('mail.mail_activity_data_email' if self.outcome in ('catalog', 'price') else 'mail.mail_activity_data_call')

    def action_save(self):
        self.ensure_one()
        rec = self.opportunity_id
        followup_access(rec)
        if rec.campaign_id.state == 'closed':
            raise UserError(_('This campaign is closed. Open a current follow-up to record new work.'))
        if not (self.note or '').strip():
            raise ValidationError(_('Describe the contact result.'))
        if self.outcome == 'declined' and not self.refusal_reason:
            raise ValidationError(_('Choose the reason for declining.'))
        if self.schedule_next and (not self.next_date or self.next_date < fields.Date.context_today(self)):
            raise ValidationError(_('Choose today or a future date for the next contact.'))
        if self.complete_activity_ids - rec.activity_ids:
            raise ValidationError(_('You can complete only activities on this follow-up.'))
        if self.next_type_id.res_model and self.next_type_id.res_model != rec._name:
            raise ValidationError(_('Choose an activity type for customer follow-ups.'))
        if self.schedule_next and (not rec.user_id or rec.purchase_detected or not rec.eligible or rec.stage == 'order_received'):
            raise UserError(_('This follow-up cannot receive another outreach task. Review its owner and eligibility.'))
        contact = self.env['sansha.crm.contact'].create({'opportunity_id': rec.id, 'channel': self.channel,
            'outcome': self.outcome, 'note': self.note, 'refusal_reason': self.refusal_reason,
            'next_contact_date': self.next_date if self.schedule_next else False})
        completed_count = len(self.complete_activity_ids)
        self.complete_activity_ids.action_feedback(feedback=self.note)
        contact._record_completed_tasks(completed_count)
        values = {'next_action_date': self.next_date if self.schedule_next else False,
                  'next_activity_type_id': self.next_type_id.id}
        if self.outcome == 'declined':
            values.update(stage='not_suitable', refusal_reason=self.refusal_reason)
        elif self.outcome == 'interested':
            values['stage'] = 'interested'
        elif self.outcome in ('no_answer', 'later', 'catalog', 'price'):
            values['stage'] = 'followup'
        rec.write(values)
        rec.message_post(body=_('Contact recorded: %(channel)s / %(outcome)s. %(note)s',
            channel=dict(self._fields['channel'].selection)[self.channel], outcome=dict(RESULTS)[self.outcome], note=self.note), subtype_xmlid='mail.mt_note')
        return {'type': 'ir.actions.act_window_close'}
