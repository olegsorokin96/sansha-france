# -*- coding: utf-8 -*-
# See LICENSE file for full copyright and licensing details.
import json
from odoo import models, fields, _
from odoo.exceptions import UserError

key_list = ['name', 'street', 'street2', 'city', 'zip', 'phone', 'state_id', 'country_id',
            'company_name']
key_list_without_company = ['name', 'street', 'street2', 'city', 'zip', 'phone', 'state_id', 'country_id', 'parent_id']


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

    def create_magento_customer(self, line, is_order=False):
        if is_order:
            data = line
            instance = line.get('instance_id')
        else:
            data = json.loads(line.data)
            instance = line.instance_id
        customer = False
        if data.get('id'):
            customer = self.__search_customer(id=data.get('id'), email=data.get('email'), instance_id=instance.id)
        if not customer:
            partner = self._create_odoo_partner(data, instance)
            values = self._prepare_magento_customer_values(partner_id=partner.id, instance=instance,
                                                           data=data, customer_id=data.get('id'))
            customer = self.create(values)
        data.update({'parent_id': customer.partner_id.id})
        self._create_customer_addresses(data, instance, is_order=is_order)
        return data

    def __search_customer(self, **kwargs):
        if kwargs.get('id') in ['Guest Customer', 'Customer Without Id']:
            return self.search([('partner_id.email', '=', kwargs.get('email')),
                                ('magento_instance_id', '=', kwargs.get('instance_id'))], limit=1)
        if kwargs.get('child'):
            return self.search([('magento_customer_id', '=', kwargs.get('customer_id')),
                                ('address_id', '=', kwargs.get('id')),
                                ('magento_instance_id', '=', kwargs.get('instance_id'))], limit=1)
        else:
            return self.search([('magento_customer_id', '=', kwargs.get('id')),
                                ('magento_instance_id', '=', kwargs.get('instance_id'))], limit=1)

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
    def _magento_order_address_matches(partner, values):
        """Compare a saved address with the order snapshot, not merely its mapping ID."""
        def clean(value):
            return ' '.join(str(value or '').split()).casefold()

        return (
            partner.country_id.id == values.get('country_id')
            and (not values.get('state_id') or partner.state_id.id == values['state_id'])
            and all(clean(partner[field]) == clean(values.get(field)) for field in
                    ('name', 'street', 'street2', 'city', 'zip', 'phone'))
        )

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
        candidates = Partner.browse()
        # Prefer an exact, active mapping for this role when possible.
        for linked in links.mapped('partner_id'):
            if linked.active and (linked == parent or linked.type == kind):
                candidates |= linked
        candidates |= Partner.search([
            ('parent_id', '=', parent.id), ('type', '=', kind),
            ('country_id', '=', country.id),
        ], order='id')
        candidates |= parent
        partner = candidates.filtered(
            lambda p: self._magento_order_address_matches(p, values))[:1]
        if not partner:
            child_values = dict(values, parent_id=parent.id)
            # Odoo derives the company from parent_id; do not relink the customer.
            child_values.pop('company_name', None)
            partner = Partner.create(child_values)
        if address_id:
            if not links:
                self.create(self._prepare_magento_customer_values(
                    instance=instance, data=data, customer_id=data.get('id'),
                    address_id=str(address_id), partner_id=partner.id))
            elif not any(self._magento_order_address_matches(link.partner_id, values)
                         for link in links):
                # Correct only stale address links belonging to this customer.
                # Never alter the main customer mapping (blank address_id).
                links[:1].write({'partner_id': partner.id})
        data[kind] = partner.id
        return partner

    def _create_customer_addresses(self, data, instance, is_order=False):
        parent_id = data.get('parent_id')
        parent_partner = self.env['res.partner'].browse(parent_id)
        company_partner = False
        for address in data.get('addresses'):
            if address.get('default_billing', False):
                partner = False
                address.update({'store_view': data.get('store_view' or False), 'store_id': data.get('store_id' or False)})
                values = self._prepare_partner_values(address, instance, parent_id=parent_id)
                values.update(self._find_state_country(address))
                if parent_partner.name == f"{address.get('firstname')} {address.get('lastname')}" and not (parent_partner.street or parent_partner.street2 or parent_partner.city or parent_partner.phone or parent_partner.zip):
                    address_type = self.__get_type(list(address.keys()))
                    street = self.__merge_street(address.get('street', []))
                    b_values = {'street': street.get('street'),
                                'street2': street.get('street2'),
                                'city': address.get('city', ''),
                                'phone': address.get('telephone', ''),
                                'zip': address.get('postcode', ''),
                                'type': address_type,
                                'vat': address.get('vat_id', '') or address.get('taxvat', '')}
                    b_values.update(self._find_state_country(address))
                    parent_partner.write(b_values)
                    company_name = address.get('company', False)
                    if company_name:
                        if instance.import_customer_as_company:
                            company_partner = self.env['res.partner'].search([('name', '=', company_name)], limit = 1)
                            if not company_partner:
                                company_partner = self.env['res.partner'].create(
                                    {'name': company_name, 'is_company': True, 'is_magento_customer': True})
                            if not parent_partner.parent_id:
                                parent_partner.write({'parent_id': company_partner.id})
                        else:
                            parent_partner.write({'company_name': company_name})
                    partner = parent_partner
                if is_order:
                    self._magento_resolve_order_address(data, address, values, instance, parent_partner)
                    continue
                if not partner:
                    if instance.import_customer_as_company:
                        company_name = address.get('company', False)
                        if company_name:
                            company_partner = self.env['res.partner'].search([('name', '=', company_name)], limit = 1)
                        if company_partner:
                            values.update({'parent_id': company_partner.id})
                        partner = self.env['res.partner']._find_partner_ept(values, key_list=key_list_without_company)
                    else:
                        partner = self.env['res.partner']._find_partner_ept(values, key_list=key_list)
                if not partner:
                    company = values.get('company_name', '')
                    vat = values.get('vat')
                    values.update({'parent_id': parent_id})
                    if 'company_name' in list(values.keys()):
                        # We will delete the company_name key form the dictionary,
                        # If we pass that key then odoo will update the value of company_name to False.
                        values.pop('company_name')
                    partner = parent_partner
                    if vat:
                        partner.write({'vat': vat})
                    if company:
                        # We will write company_name because we can not pass the company_name and
                        # parent_id together when we write the customer.
                        if instance.import_customer_as_company:
                            company_id = self.env['res.partner'].search([('name', '=', company)], limit = 1)
                            if company_id:
                                if not company_id.parent_id:
                                    if parent_partner.parent_id and not parent_partner.parent_id == company_id:
                                        company_id.write({'parent_id': parent_partner.parent_id.id})
                                    elif parent_partner not in company_id.child_ids:
                                        company_id.write({'parent_id': parent_partner.id})
                            else:
                                if parent_partner.parent_id:
                                    company_id = self.env['res.partner'].create(
                                        {'name': company, 'is_company': True, 'is_magento_customer': True,
                                         'parent_id': parent_partner.parent_id.id})
                                else:
                                    company_id = self.env['res.partner'].create(
                                        {'name': company, 'is_company': True, 'is_magento_customer': True,
                                         'parent_id': parent_partner.id})
                            partner.write({'parent_id': company_id.id})
                        else:
                            partner.write({'company_name': company})
                customer = self.__search_customer(child=True, id=address.get('id'),
                                                  customer_id=address.get('customer_id'),
                                                  instance_id=instance.id)
                if not customer:
                    # If customer not found in layer then we will create the customer in layer.
                    layer_values = self._prepare_magento_customer_values(instance=instance, data=data,
                                                                         customer_id=address.get(
                                                                             'customer_id'),
                                                                         address_id=address.get('id'),
                                                                         partner_id=partner.id)
                    customer.create(layer_values)
                data.update({values.get('type'): partner.id})
        for address in data.get('addresses'):
            if not address.get('default_billing', False):
                address.update({'store_view': data.get('store_view' or False), 'store_id': data.get('store_id' or False)})
                values = self._prepare_partner_values(address, instance, parent_id=parent_id)
                values.update(self._find_state_country(address))
                if is_order:
                    self._magento_resolve_order_address(data, address, values, instance, parent_partner)
                    continue
                if instance.import_customer_as_company:
                    company_name = address.get('company', False)
                    if company_name:
                        company_partner = self.env['res.partner'].search([('name', '=', company_name)], limit = 1)
                    if company_partner:
                        values.update({'parent_id': company_partner.id})
                    partner = self.env['res.partner']._find_partner_ept(values, key_list=key_list_without_company)
                else:
                    partner = self.env['res.partner']._find_partner_ept(values, key_list=key_list)
                # if (partner.parent_name == values.get('company_name',
                #                                       '') and instance.import_customer_as_company) or not partner:
                if not partner:
                    company = values.get('company_name', '')
                    vat = values.get('vat')
                    values.update({'parent_id': parent_id})
                    if 'company_name' in list(values.keys()):
                        # We will delete the company_name key form the dictionary,
                        # If we pass that key then odoo will update the value of company_name to False.
                        values.pop('company_name')
                    partner = parent_partner
                    if vat:
                        partner.write({'vat': vat})
                    if company:
                        # We will write company_name because we can not pass the company_name and
                        # parent_id together when we write the customer.
                        if instance.import_customer_as_company:
                            company_id = self.env['res.partner'].search([('name', '=', company)], limit = 1)
                            if company_id:
                                if not company_id.parent_id:
                                    if parent_partner.parent_id and not parent_partner.parent_id == company_id:
                                        company_id.write({'parent_id': parent_partner.parent_id.id})
                                    elif parent_partner not in company_id.child_ids:
                                        company_id.write({'parent_id': parent_partner.id})
                            else:
                                if parent_partner.parent_id:
                                    company_id = self.env['res.partner'].create(
                                        {'name': company, 'is_company': True, 'is_magento_customer': True,
                                         'parent_id': parent_partner.parent_id.id})
                                else:
                                    company_id = self.env['res.partner'].create(
                                        {'name': company, 'is_company': True, 'is_magento_customer': True,
                                         'parent_id': parent_partner.id})
                            partner.write({'parent_id': company_id.id})
                        else:
                            partner.write({'company_name': company})
                customer = self.__search_customer(child=True, id=address.get('id'),
                                                  customer_id=address.get('customer_id'),
                                                  instance_id=instance.id)
                if not customer:
                    # If customer not found in layer then we will create the customer in layer.
                    layer_values = self._prepare_magento_customer_values(instance=instance, data=data,
                                                                         customer_id=address.get(
                                                                             'customer_id'),
                                                                         address_id=address.get('id'),
                                                                         partner_id=partner.id)
                    customer.create(layer_values)
                data.update({values.get('type'): partner.id})
        return True

    def _create_odoo_partner(self, data, instance):
        partner = self.env['res.partner']
        partner = partner.search([('email', '=ilike', data.get('email'))])
        if len(partner) > 1:
            # If we found more than 1 customer with same email then we are getting
            # any one customer from it which have not parent_id set.
            partner = partner.search([('email', '=', data.get('email')),
                                      ('parent_id', '=', False)], limit=1)
        if not partner:
            # Add contact=True to identify the address type. Remove the keys from the contact
            # type customer to make the identification of customer easily.
            data.update({'contact': True})
            if 'default_billing' in list(data.keys()):
                del data['default_billing']
            if 'default_shipping' in list(data.keys()):
                del data['default_shipping']
            values = self._prepare_partner_values(data, instance)
            values.update(self._find_state_country(data))
            partner = self.env['res.partner'].create(values)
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
