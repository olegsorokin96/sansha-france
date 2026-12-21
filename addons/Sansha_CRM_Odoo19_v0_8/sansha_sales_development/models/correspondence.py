from odoo import api, Command, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import plaintext2html
from ..sales_core import normalize_email, is_automatic_mail, single_recipient_address
from .work import followup_access


class MailGateway(models.AbstractModel):
    _inherit = 'mail.thread'

    def _message_route_process(self,message,message_dict,routes):
        # Preserve native routing/duplicate detection and attachment handling.
        # Extra context is used only by this addon's existing-thread mail hook.
        if any(route[0]=='sansha.crm.opportunity' for route in routes or []):
            contextual=self.with_context(sd_incoming_message_id=message_dict.get('message_id'),
                sd_incoming_automatic=is_automatic_mail(message) or bool(message_dict.get('is_bounce')))
            return super(MailGateway,contextual)._message_route_process(message,message_dict,routes)
        return super()._message_route_process(message,message_dict,routes)


class OpportunityMail(models.Model):
    _inherit = 'sansha.crm.opportunity'

    correspondence_ids = fields.Many2many('mail.message',compute='_compute_correspondence',string='Customer Email History')
    email_alias_id = fields.Many2one('mail.alias',readonly=True,copy=False,ondelete='set null')
    email_tracking_address = fields.Char(related='email_alias_id.alias_full_name',string='BCC / Forward Address')

    def write(self,vals):
        if 'email_alias_id' in vals:
            raise AccessError(_('Use Enable Email Tracking to configure the fixed customer email route.'))
        vals=dict(vals)
        if vals.get('primary_person_id') and 'email_to' not in vals:
            person=self.env['sansha.crm.person'].browse(vals['primary_person_id'])
            vals['email_to']=person.contact_id.email or ''
        return super().write(vals)

    @api.onchange('primary_person_id')
    def _onchange_primary_recipient(self):
        if self.primary_person_id:
            self.email_to=self.primary_person_id.contact_id.email or ''

    def _compute_correspondence(self):
        for rec in self:
            histories=self.search([('company_id','=',rec.company_id.id),('account_key','=',rec.account_key)])
            # Native email records and externally addressed chatter comments.
            rec.correspondence_ids=self.env['mail.message'].search([
                ('model','=',rec._name),('res_id','in',histories.ids),
                '|',('message_type','in',['email','email_outgoing','out_of_office']),
                '&',('message_type','=','comment'),('subtype_id.internal','=',False)],order='date desc,id desc')

    def _customer_email_addresses(self):
        self.ensure_one()
        people=self.env['res.partner'].with_context(active_test=False).search([
            ('commercial_partner_id','in',self._account_members().ids)])
        return {address for address in (normalize_email(p.email) for p in people) if address}

    def _compose_customer_email(self,recipient,subject,body):
        self.ensure_one()
        followup_access(self)
        recipient.ensure_one()
        if self.campaign_id.state=='closed': raise UserError(_('This campaign is closed.'))
        if recipient.commercial_partner_id not in self._account_members() or not normalize_email(recipient.email):
            raise UserError(_('Select a customer contact with a valid email address.'))
        return {'type':'ir.actions.act_window','name':_('Review and Send Email'),'res_model':'mail.compose.message',
            'view_mode':'form','target':'new','context':{
                'default_model':self._name,'default_res_ids':self.ids,'default_composition_mode':'comment',
                'default_partner_ids':[Command.set(recipient.ids)],'default_subject':subject,
                'default_body':plaintext2html(body or ''),'default_subtype_xmlid':'mail.mt_comment',
                'allowed_company_ids':[self.company_id.id],
                **({'default_email_from':self.env.user.email_formatted} if normalize_email(self.env.user.email) else {}),
                'mail_post_autofollow':False}}

    def _draft_recipient(self):
        self.ensure_one()
        try:
            address=single_recipient_address(self.email_to)
        except ValueError:
            raise UserError(_('Enter one valid recipient email address in Email Draft. For multiple recipients, use the Odoo email composer.'))
        if not address:
            return self.primary_person_id.contact_id or self.partner_id
        people=self.env['res.partner'].search([('commercial_partner_id','in',self._account_members().ids)])
        matches=people.filtered(lambda person:normalize_email(person.email)==address)
        if not matches:
            raise UserError(_('The draft email does not match an active contact of this customer. Add the contact under this organization or choose an existing address.'))
        primary=self.primary_person_id.contact_id
        return primary if primary in matches else self.partner_id if self.partner_id in matches else matches.sorted('id')[:1]

    def action_compose_email(self):
        self.ensure_one()
        followup_access(self)
        return self._compose_customer_email(self._draft_recipient(),self.subject,self.body)

    def _message_post_after_hook(self,message,msg_values):
        result=super()._message_post_after_hook(message,msg_values)
        if (message.message_type!='email' or self.env.context.get('sd_incoming_automatic') or
            not self.env.context.get('sd_incoming_message_id') or self.env.context.get('sd_incoming_message_id')!=message.message_id):
            return result
        if message.author_id.user_ids.filtered(lambda user:not user.share):
            return result
        for rec in self:
            # The native gateway posts as OdooBot. Resume business actions as the
            # current assigned employee, preserving company and owner rules.
            owner=rec.user_id
            if (not owner or not owner.active or rec.campaign_id.state=='closed' or
                rec.company_id not in owner.company_ids or not owner.has_group('sansha_sales_development.group_user')):
                continue
            tracked=rec.with_user(owner).with_company(rec.company_id)
            sender=normalize_email(message.email_from)
            if not sender or sender not in tracked._customer_email_addresses(): continue
            offers=tracked.env['sansha.crm.offer'].search([('opportunity_id','=',tracked.id),
                ('state','=','waiting'),('recipient_email','=',sender)])
            offers._record_customer_reply(message)
        return result

    @api.model_create_multi
    def create(self,vals_list):
        if any('email_alias_id' in vals for vals in vals_list):
            raise AccessError(_('Create the customer first, then enable email tracking.'))
        return super().create(vals_list)

    def action_enable_email_tracking(self):
        if not self.env.user.has_group('sansha_sales_development.group_manager'):
            raise AccessError(_('Only a CRM manager can create customer email routes.'))
        self.check_access('write')
        model_id=self.env['ir.model']._get_id(self._name)
        for rec in self:
            if rec.email_alias_id: continue
            if not rec.company_id.alias_domain_id:
                raise UserError(_('Configure the company email alias domain and incoming routing in Odoo first.'))
            # Narrow metadata elevation only: a fixed alias points to this
            # authorized existing record. Purchase/history searches never sudo.
            alias=self.env['mail.alias'].sudo().with_company(rec.company_id).create({
                'alias_name':'sansha-crm-%s-%s' % (rec.company_id.id,rec.id),
                'alias_domain_id':rec.company_id.alias_domain_id.id,'alias_model_id':model_id,
                'alias_force_thread_id':rec.id,'alias_parent_model_id':model_id,
                'alias_parent_thread_id':rec.id,'alias_contact':'partners','alias_defaults':'{}'})
            super(OpportunityMail,rec).write({'email_alias_id':alias.id})
        return True

    def unlink(self):
        aliases=self.email_alias_id
        result=super().unlink()
        aliases.sudo().unlink()
        return result
