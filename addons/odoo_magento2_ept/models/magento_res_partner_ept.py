# -*- coding: utf-8 -*-
# See LICENSE file for full copyright and licensing details.
import json
from odoo import models, fields, _
from odoo.exceptions import UserError

class MagentoResPartnerEpt(models.Model):
    _name = "magento.res.partner.ept"
    _description = "Magento Res Partner"

    partner_id = fields.Many2one(comodel_name="res.partner", string="Customer", ondelete='cascade')
    magento_instance_id = fields.Many2one(comodel_name='magento.instance', string='Instance',
                                          help="This field relocates magento instance")
    magento_website_id = fields.Many2one(comodel_name="magento.website", string="Website",
                                         help="Magento Website")
    magento_customer_id = fields.Char(string="Magento Customer", help="Magento Customer Id")
    address_id = fields.Char(string="Address", help="Address Id")

    @staticmethod
    def _email_key(email):
        return str(email or '').strip().casefold()

    def _magento_main_partner_by_email(self, email, preferred=None):
        """One identity per exact case-insensitive email, regardless of type/instance."""
        Partner = self.env['res.partner'].with_context(active_test=False)
        key = self._email_key(email)
        if not key:
            return Partner.browse()
        domain = [('email', '=ilike', key)]
        if 'email_normalized' in Partner._fields:
            domain = ['|', ('email_normalized', '=', key)] + domain
        matches = Partner.search(domain, order='id').filtered(
            lambda p: self._email_key(p.email) == key)
        main = Partner.browse()
        for candidate in matches:
            if candidate.parent_id and candidate.type in ('invoice', 'delivery', 'other'):
                root = candidate.parent_id
                if self._email_key(root.email) in ('', key):
                    main |= root
            else:
                main |= candidate
        if not main and matches:
            # An address email that belongs to another customer is ambiguous.
            # Do not silently duplicate it or send orders to an unrelated customer.
            raise UserError(_('Magento email belongs to an address of another customer. Review the contact.'))
        if preferred and preferred in main and (preferred.active or not main.filtered('active')):
            return preferred
        return (main.filtered('active') or main)[:1]

    def _magento_main_links(self, data, instance):
        identity = data.get('id')
        if not identity:
            return self.browse()
        domain = [('magento_instance_id', '=', instance.id),
                  ('magento_customer_id', '=', str(identity)),
                  ('address_id', 'in', [False, ''])]
        if identity in ('Guest Customer', 'Customer Without Id'):
            key = self._email_key(data.get('email'))
            if not key:
                return self.browse()
            domain.append(('partner_id.email', '=ilike', key))
        links = self.with_context(active_test=False).search(domain, order='id')
        if identity in ('Guest Customer', 'Customer Without Id'):
            links = links.filtered(lambda link: self._email_key(link.partner_id.email) == key)
        return links

    def create_magento_customer(self, line, is_order=False):
        if is_order:
            data = line
            instance = line.get('instance_id')
        else:
            data = json.loads(line.data)
            instance = line.instance_id
        data['email'] = str(data.get('email') or '').strip() or False
        if data['email']:
            self.env.cr.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))',
                                ('sansha-magento-email:' + self._email_key(data['email']),))
            if not self.env.cr.fetchone()[0]:
                raise UserError(_('Another Magento import is processing this email. Retry the queue.'))
        links = self._magento_main_links(data, instance)
        preferred = links[:1].partner_id
        # The email is authoritative; a Magento ID must not create another
        # customer or cause a linked address to become the main customer.
        partner = self._magento_main_partner_by_email(data.get('email'), preferred)
        if not partner:
            partner = preferred
            if partner and partner.parent_id and partner.type in ('invoice', 'delivery', 'other'):
                partner = partner.parent_id
        if not partner:
            if not data.get('email') and data.get('id') in (False, None, 'Guest Customer', 'Customer Without Id'):
                raise UserError(_('Magento guest customer has no email or stable customer ID.'))
            partner = self._create_odoo_partner(data, instance)
        if data.get('email') and not partner.email:
            partner.write({'email': data['email']})
        if links:
            stale = links.filtered(lambda link: link.partner_id != partner)
            if stale:
                stale.write({'partner_id': partner.id})
        else:
            self.create(self._prepare_magento_customer_values(
                partner_id=partner.id, instance=instance, data=data, customer_id=data.get('id')))
        data['parent_id'] = partner.id
        self._create_customer_addresses(data, instance, is_order=is_order)
        return data

    @staticmethod
    def _prepare_magento_customer_values(**kwargs):
        instance = kwargs.get('instance')
        data = kwargs.get('data')
        website = instance.magento_website_ids.filtered(
            lambda w: int(w.magento_website_id) == data.get('website_id'))
        return {
            'partner_id': kwargs.get('partner_id'),
            'magento_instance_id': instance.id,
            'magento_website_id': website and website.id,
            'magento_customer_id': kwargs.get('customer_id'),
            'address_id': kwargs.get('address_id', '')
        }

    def _find_state_country(self, data):
        partner = self.env['res.partner']
        country = partner.get_country(data.get('country_id'))
        state_code = data.get('region', {}).get('region_code')
        zip_code = data.get('postcode')
        state = partner.create_or_update_state_ept(data.get('country_id'), state_code, zip_code,
                                                   country_obj=country)
        return {
            'country_id': country.id,
            'state_id': state.id
        }

    @staticmethod
    def _address_text(value):
        return ' '.join(str(value or '').split()).casefold()

    def _address_name_matches(self, left, right, primary=False):
        left, right = self._address_text(left), self._address_text(right)
        if left == right:
            return True
        # Magento sometimes appends a local-script spelling after a comma.
        # Only relax this for the actual account holder.
        return bool(primary and left and right and
                    (left == right.split(',')[0].strip() or right == left.split(',')[0].strip()))

    def _magento_placeholder_name(self, partner, values):
        """Only an email standing in for a name, on the same account."""
        key = self._email_key(partner.email)
        return bool(not partner.is_company and key
                    and self._email_key(partner.name) == key
                    and self._email_key(values.get('email')) == key
                    and self._address_text(values.get('name'))
                    and '@' not in str(values.get('name') or '')
                    and values['type'] == 'invoice')

    def _magento_street_key(self, street, street2, city, zip_code):
        """Ignore a repeated postal/city line; preserve real apartment/address text."""
        line1, line2 = self._address_text(street), self._address_text(street2)
        city, zip_code = self._address_text(city), self._address_text(zip_code)
        if city and zip_code and line2 in (f'{zip_code} {city}', f'{city} {zip_code}'):
            line2 = ''
        # A street split across two fields is equivalent to the same words on one line.
        return ' '.join((line1 + ' ' + line2).split())

    @staticmethod
    def _magento_phone_key(phone):
        return ''.join(c for c in str(phone or '') if c.isdigit())

    def _magento_order_address_matches(self, partner, values, primary=False):
        country = values.get('country_id')
        if not country or (partner.country_id and partner.country_id.id != country):
            return False
        if not partner.country_id and not primary:
            return False
        if partner.state_id and values.get('state_id') and partner.state_id.id != values['state_id']:
            return False
        if not (self._address_name_matches(partner.name, values.get('name'), primary)
                or (primary and self._magento_placeholder_name(partner, values))):
            return False
        street = self._magento_street_key(partner.street, partner.street2, partner.city, partner.zip)
        source_street = self._magento_street_key(values.get('street'), values.get('street2'),
                                                values.get('city'), values.get('zip'))
        if not street or street != source_street:
            return False
        if not all(self._address_text(partner[field]) == self._address_text(values.get(field)) for field in ('city', 'zip')):
            return False
        # A missing country can only be filled on a positively identified main person
        # at a complete matching physical address; never infer country from a name alone.
        if not partner.country_id and not (self._address_text(partner.city) and self._address_text(partner.zip)
                                          and self._email_key(partner.email)
                                          and self._email_key(partner.email) == self._email_key(values.get('email'))):
            return False
        if partner.vat and values.get('vat') and self._address_text(partner.vat) != self._address_text(values['vat']):
            return False
        # Formatting and a missing phone are not new physical addresses; a different
        # nonempty phone may identify another recipient and is not silently discarded.
        phone, source_phone = self._magento_phone_key(partner.phone), self._magento_phone_key(values.get('phone'))
        return not (phone and source_phone and phone != source_phone)

    def _magento_enrich_matching_primary(self, partner, values):
        """Fill only absent values and replace a verified email-name placeholder."""
        patch = {}
        if self._magento_placeholder_name(partner, values):
            patch['name'] = values['name']
        for field in ('country_id', 'state_id', 'phone', 'vat'):
            if not partner[field] and values.get(field):
                patch[field] = values[field]
        if values.get('company_name') and not partner.is_company and not partner.company_name:
            patch['company_name'] = values['company_name']
        if patch:
            partner.write(patch)

    def _magento_resolve_order_address(self, data, address, values, instance, parent):
        """Keep the original customer; resolve a role-specific order address under it.

        An existing mapping can be wrong or stale. Never rewrite a historical address
        or attach another customer's contact just because an address ID matches.
        """
        Partner = self.env['res.partner']
        kind = values['type']
        country = self.env['res.country'].browse(values.get('country_id'))
        if not country or country.code.upper() != (address.get('country_id') or '').upper():
            raise UserError(_('Magento order address has no valid country.'))
        # A customer-address ID is stable; an order-address entity ID is not.
        address_id = address.get('_sansha_customer_address_id')
        links = self.browse()
        if address_id:
            links = self.search([
                ('magento_instance_id', '=', instance.id),
                ('magento_customer_id', '=', str(data.get('id'))),
                ('address_id', '=', str(address_id)),
                '|', ('partner_id', '=', parent.id),
                     ('partner_id.parent_id', '=', parent.id),
            ], order='id')
        # Identical invoice and delivery snapshots can use the same record.
        # Prefer the primary contact to avoid unnecessary child addresses.
        candidates = parent
        for linked in links.mapped('partner_id'):
            if linked.active and (linked == parent or linked.type in ('invoice', 'delivery', 'other')):
                candidates |= linked
        candidates |= Partner.search([
            ('parent_id', '=', parent.id), ('type', 'in', ['invoice', 'delivery', 'other']),
            ('country_id', '=', country.id),
        ], order='id')
        partner = candidates.filtered(
            lambda p: self._magento_order_address_matches(p, values, p == parent))[:1]
        if partner == parent:
            self._magento_enrich_matching_primary(partner, values)
        if not partner:
            child_values = dict(values, parent_id=parent.id, email=False, customer_rank=0, is_company=False)
            # An address is not a second customer account; never copy the account email.
            child_values.pop('company_name', None)
            partner = Partner.create(child_values)
        if address_id:
            if not links:
                self.create(self._prepare_magento_customer_values(
                    instance=instance, data=data, customer_id=data.get('id'),
                    address_id=str(address_id), partner_id=partner.id))
            elif links[:1].partner_id != partner:
                # Correct only stale address links belonging to this customer.
                # Never alter the main customer mapping (blank address_id).
                links[:1].write({'partner_id': partner.id})
        data[kind] = partner.id
        return partner

    def _create_customer_addresses(self, data, instance, is_order=False):
        parent = self.env['res.partner'].browse(data['parent_id'])
        addresses = data.get('addresses') or []
        # Billing first lets a new contact hold its own physical address.
        addresses = sorted(addresses, key=lambda a: not a.get('default_billing', False))
        for source in addresses:
            address = dict(source)
            address.update({'store_view': data.get('store_view'), 'store_id': data.get('store_id')})
            if not is_order:
                address['_sansha_customer_address_id'] = address.get('id')
            # Customer API includes false default flags; only true flags identify roles.
            for flag in ('default_billing', 'default_shipping'):
                if not address.get(flag):
                    address.pop(flag, None)
            values = self._prepare_partner_values(address, instance, parent_id=parent.id)
            values.update(self._find_state_country(address))
            if address.get('default_billing') and not (parent.street or parent.street2 or parent.city or parent.zip) \
                    and (self._address_name_matches(parent.name, values['name'], primary=True) \
                         or self._magento_placeholder_name(parent, values)) \
                    and (not parent.country_id or parent.country_id.id == values['country_id']) \
                    and (not parent.phone or not values.get('phone') or self._magento_phone_key(parent.phone) == self._magento_phone_key(values.get('phone'))):
                # Enrich a blank primary card; replace only an email-name placeholder.
                patch = {key: values[key] for key in ('street', 'street2', 'city', 'zip', 'phone', 'country_id', 'state_id')}
                if parent.phone and not values.get('phone'):
                    patch.pop('phone', None)
                if parent.state_id and not values.get('state_id'):
                    patch.pop('state_id', None)
                if values.get('vat') and not parent.vat:
                    patch['vat'] = values['vat']
                if self._magento_placeholder_name(parent, values):
                    patch['name'] = values['name']
                company_name = values.get('company_name')
                if company_name and not parent.is_company and not parent.company_name:
                    patch['company_name'] = company_name
                parent.write(patch)
            self._magento_resolve_order_address(data, address, values, instance, parent)
            if address.get('default_billing') and address.get('default_shipping'):
                data['delivery'] = data['invoice']
        return True

    def _create_odoo_partner(self, data, instance):
        partner = self._magento_main_partner_by_email(data.get('email'))
        if not partner:
            data.update({'contact': True})
            data.pop('default_billing', None)
            data.pop('default_shipping', None)
            values = self._prepare_partner_values(data, instance)
            values.update(self._find_state_country(data))
            vals = dict(values, is_company=False, parent_id=False, type='contact')
            partner = self.env['res.partner'].create(vals)
        return partner

    @staticmethod
    def __get_type(keys):
        address_type = 'other'
        if 'default_billing' in keys:
            address_type = 'invoice'
        elif 'default_shipping' in keys:
            address_type = 'delivery'
        elif 'contact' in keys:
            address_type = 'contact'
        return address_type

    def _prepare_partner_values(self, data, instance, **kwargs):
        address_type = self.__get_type(list(data.keys()))
        street = self.__merge_street(data.get('street', []))
        magento_store = data.get('store_view') or self.env['magento.storeview'].search(
            [('magento_storeview_id', '=', data.get('store_id'))], limit=1)
        values = {
            'name': f"{data.get('firstname')} {data.get('lastname')}",
            'email': data.get('email'),
            'vat': data.get('vat_id', '') or data.get('taxvat', ''),
            'customer_rank': 1,
            'is_magento_customer': True,
            'street': street.get('street'),
            'street2': street.get('street2'),
            'city': data.get('city', ''),
            'phone': data.get('telephone', ''),
            'zip': data.get('postcode', ''),
            'lang': magento_store.lang_id.code,
            'company_name': data.get('company', False),
            'type': address_type,
            'parent_id': kwargs.get('parent_id', False)
        }
        values = self.env['res.partner'].remove_special_chars_from_partner_vals(values)
        return values

    @staticmethod
    def __merge_street(streets):
        street1 = street2 = ''
        if len(streets):
            street1 = streets[0]
            if len(streets) == 2:
                street2 = streets[1]
            elif len(streets) == 3:
                street2 = f"{streets[1]}, {streets[2]}"
            elif len(streets) == 4:
                street2 = f"{streets[1]}, {streets[2]}, {streets[3]}"
        return {
            'street': street1,
            'street2': street2
        }
