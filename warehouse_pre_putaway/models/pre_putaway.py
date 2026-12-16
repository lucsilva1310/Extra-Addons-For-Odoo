from markupsafe import Markup
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.float_utils import float_compare


class StockLocation(models.Model):
    _inherit = 'stock.location'

    allow_pallet_putaway = fields.Boolean(
        string='Apta para paletas',
        default=False,
        copy=False,
        help='Permite seleccionar o escanear esta ubicación en Pre Ubicación.',
    )
    pallet_capacity = fields.Integer(
        string='Capacidad (paletas)',
        default=1,
        copy=False,
        help='Máximo de paletas permitidas en este hueco (1 = individual; 0 = sin límite).',
    )
    active_pallet_count = fields.Integer(
        string='Paletas en rack',
        compute='_compute_pallet_slot_metrics',
    )
    pallet_physical_qty = fields.Float(
        string='Stock (Uds)',
        compute='_compute_pallet_slot_metrics',
        digits='Product Unit of Measure',
    )
    pallet_available_slots = fields.Integer(
        string='Libres',
        compute='_compute_pallet_slot_metrics',
    )
    is_pallet_slot_free = fields.Boolean(
        string='Vacía',
        compute='_compute_pallet_slot_metrics',
        search='_search_is_pallet_slot_free',
    )

    def _get_pallet_occupancy_data(self):
        Putaway = self.env['stock.pre.putaway'].sudo()
        Quant = self.env['stock.quant'].sudo()
        result = {}
        for loc in self:
            if not loc.allow_pallet_putaway:
                result[loc.id] = {
                    'pending': 0,
                    'physical_qty': 0.0,
                    'free_slots': 0,
                    'is_free': False,
                }
                continue

            pending = Putaway.search_count([
                ('location_id', '=', loc.id),
                ('state', 'in', ('stored', 'partial')),
            ])
            quants = Quant.search([
                ('location_id', 'child_of', loc.id),
                ('quantity', '>', 0),
            ])
            physical_qty = sum(quants.mapped('quantity'))
            physical_slots = 1 if float_compare(physical_qty, 0.0, precision_digits=4) > 0 else 0

            if loc.pallet_capacity > 0:
                free_slots = max(0, loc.pallet_capacity - (pending + physical_slots))
                is_free = free_slots > 0
            else:
                free_slots = 999
                is_free = True

            result[loc.id] = {
                'pending': pending,
                'physical_qty': physical_qty,
                'free_slots': free_slots,
                'is_free': is_free,
            }
        return result

    def _compute_pallet_slot_metrics(self):
        occ_map = self._get_pallet_occupancy_data()
        for loc in self:
            data = occ_map.get(loc.id, {})
            loc.active_pallet_count = data.get('pending', 0)
            loc.pallet_physical_qty = data.get('physical_qty', 0.0)
            loc.pallet_available_slots = data.get('free_slots', 0)
            loc.is_pallet_slot_free = data.get('is_free', False)

    @api.model
    def _search_is_pallet_slot_free(self, operator, value):
        pallet_locs = self.sudo().search([
            ('allow_pallet_putaway', '=', True),
            ('usage', '=', 'internal'),
        ])
        occ_map = pallet_locs._get_pallet_occupancy_data()
        want_free = bool(value) if operator == '=' else not bool(value)
        matched_ids = [
            loc_id for loc_id, info in occ_map.items()
            if info['is_free'] is want_free
        ]
        return [('id', 'in', matched_ids)]

    def action_view_location_pre_putaways(self):
        self.ensure_one()
        return {
            'name': _('Paletas en %s') % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'stock.pre.putaway',
            'views': [(False, 'tree'), (False, 'form')],
            'view_mode': 'tree,form',
            'domain': [('location_id', '=', self.id)],
            'context': {'default_location_id': self.id},
        }

    def action_select_for_pda(self):
        self.ensure_one()
        wizard_id = self.env.context.get('pda_wizard_id')
        if not wizard_id:
            return {'type': 'ir.actions.act_window_close'}

        self._check_pallet_slot_available(raise_error=True)
        wizard = self.env['stock.pre.putaway.pda'].browse(wizard_id).exists()
        if wizard:
            wizard.write({'location_id': self.id})
            return wizard._reload_pda_view()
        return {'type': 'ir.actions.act_window_close'}

    def _check_pallet_slot_available(self, exclude_putaway_id=None, raise_error=True):
        self.ensure_one()
        error_msg = False

        if self.usage != 'internal' or not self.allow_pallet_putaway:
            error_msg = _('Ubicación "%s" no habilitada para paletas.') % self.display_name

        if not error_msg:
            if getattr(self, 'restrict_internal_incoming', False):
                error_msg = _('Ubicación "%s" tiene bloqueada la entrada en traslados.') % self.display_name

        if not error_msg and 'is_basket_storage_zone' in self._fields:
            ancestor_ids = [int(x) for x in (self.parent_path or '').split('/') if x] or [self.id]
            depot_zone = self.sudo().search([
                ('id', 'in', ancestor_ids),
                ('is_basket_storage_zone', '=', True),
            ], limit=1)
            if depot_zone:
                error_msg = _(
                    'Ubicación "%s" pertenece a "%s" (zona de cestas vacías).'
                ) % (self.display_name, depot_zone.display_name)

        if not error_msg and self.pallet_capacity > 0:
            domain = [
                ('location_id', '=', self.id),
                ('state', 'in', ('stored', 'partial')),
            ]
            if exclude_putaway_id:
                domain.append(('id', '!=', exclude_putaway_id))

            pending_pallets = self.env['stock.pre.putaway'].sudo().search(domain, order='create_date asc')
            pending_count = len(pending_pallets)

            quants = self.env['stock.quant'].sudo().search([
                ('location_id', 'child_of', self.id),
                ('quantity', '>', 0),
            ])
            physical_qty = sum(quants.mapped('quantity'))
            physical_slots = 1 if float_compare(physical_qty, 0.0, precision_digits=4) > 0 else 0

            if (pending_count + physical_slots) >= self.pallet_capacity:
                if pending_pallets:
                    first_pal = pending_pallets[0]
                    error_msg = _(
                        'Hueco "%s" ocupado por %s (%s).'
                    ) % (self.display_name, first_pal.name, first_pal.picking_id.display_name or first_pal.partner_id.display_name)
                else:
                    error_msg = _(
                        'Hueco "%s" ocupado (%g uds en stock).'
                    ) % (self.display_name, physical_qty)

        if error_msg and raise_error:
            raise ValidationError(error_msg)
        return (not bool(error_msg)), error_msg


class StockPickingType(models.Model):
    _inherit = 'stock.picking.type'

    auto_reconcile_pre_putaway = fields.Boolean(
        string='Conciliar pre ubicación al validar',
        default=False,
        help='Al validar una recepción de este tipo, concilia sus paletas pre ubicadas y traslada el stock al rack.',
    )
    warn_pre_putaway_discrepancy = fields.Boolean(
        string='Alertar discrepancias antes de validar',
        default=True,
        help='Si los productos o cantidades de la recepción no coinciden con las paletas en rack vinculadas, pide confirmación antes de validar.',
    )
    adjust_chained_putaway_moves = fields.Boolean(
        string='Ajustar traslado en 2 pasos',
        default=True,
        help='En recepciones de 2 pasos, descuenta o cancela el traslado interno genérico por las unidades ya movidas a rack.',
    )


class StockPrePutaway(models.Model):
    _name = 'stock.pre.putaway'
    _description = 'Paleta Pre Ubicada'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date asc, id asc'

    name = fields.Char(
        string='Paleta',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('Nuevo'),
    )
    picking_id = fields.Many2one(
        'stock.picking',
        string='Recepción / Orden de Compra',
        tracking=True,
        index=True,
        domain="[('picking_type_code', '=', 'incoming'), ('picking_type_id.auto_reconcile_pre_putaway', '=', True), ('state', 'not in', ('done', 'cancel'))]",
    )
    is_picking_cancelled = fields.Boolean(
        string='Recepción cancelada',
        compute='_compute_is_picking_cancelled',
        store=True,
    )
    purchase_origin = fields.Char(
        string='Orden de Compra / Origen',
        related='picking_id.origin',
        store=True,
        readonly=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Proveedor',
        related='picking_id.partner_id',
        store=True,
        readonly=True,
        index=True,
    )
    commercial_partner_id = fields.Many2one(
        'res.partner',
        string='Empresa',
        related='partner_id.commercial_partner_id',
        store=True,
        index=True,
    )
    location_id = fields.Many2one(
        'stock.location',
        string='Ubicación',
        required=True,
        tracking=True,
        index=True,
        domain="[('allow_pallet_putaway', '=', True), ('usage', '=', 'internal'), ('is_pallet_slot_free', '=', True)]",
    )
    invoice_ref = fields.Char(
        string='N° Factura / Guía',
        tracking=True,
        index=True,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Usuario',
        default=lambda self: self.env.user,
        required=True,
        readonly=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Compañía',
        default=lambda self: self.env.company,
        required=True,
        readonly=True,
    )
    state = fields.Selection(
        selection=[
            ('stored', 'En Rack'),
            ('partial', 'Parcial'),
            ('done', 'Conciliada'),
            ('cancel', 'Cancelada'),
        ],
        string='Estado',
        default='stored',
        required=True,
        tracking=True,
        index=True,
    )
    line_ids = fields.One2many(
        'stock.pre.putaway.line',
        'putaway_id',
        string='Productos',
        copy=True,
    )
    picking_ids = fields.Many2many(
        'stock.picking',
        'stock_pre_putaway_internal_picking_rel',
        'putaway_id',
        'picking_id',
        string='Traslados Internos',
        readonly=True,
    )
    picking_count = fields.Integer(
        string='Traslados',
        compute='_compute_picking_count',
    )
    incoming_picking_ids = fields.Many2many(
        'stock.picking',
        'stock_pre_putaway_incoming_picking_rel',
        'putaway_id',
        'picking_id',
        string='Recepciones Vinculadas',
        readonly=True,
    )
    incoming_picking_count = fields.Integer(
        string='Recepciones',
        compute='_compute_incoming_picking_count',
    )
    has_unmapped_lines = fields.Boolean(
        string='Prod. nuevo',
        compute='_compute_totals',
        store=True,
    )
    total_qty = fields.Float(
        string='Total',
        compute='_compute_totals',
        digits='Product Unit of Measure',
    )
    total_reconciled = fields.Float(
        string='Conciliado',
        compute='_compute_totals',
        digits='Product Unit of Measure',
    )
    notes = fields.Text(string='Notas')

    def init(self):
        self.env.cr.execute("""
            UPDATE stock_pre_putaway sp
            SET picking_id = sub.picking_id
            FROM (
                SELECT DISTINCT ON (putaway_id) putaway_id, picking_id
                FROM stock_pre_putaway_incoming_picking_rel
                ORDER BY putaway_id, picking_id DESC
            ) sub
            WHERE sp.id = sub.putaway_id
              AND sp.picking_id IS NULL
        """)

    @api.depends('picking_id', 'picking_id.state')
    def _compute_is_picking_cancelled(self):
        for rec in self:
            rec.is_picking_cancelled = bool(rec.picking_id and rec.picking_id.state == 'cancel')

    @api.depends('picking_ids')
    def _compute_picking_count(self):
        for rec in self:
            rec.picking_count = len(rec.picking_ids)

    @api.depends('incoming_picking_ids')
    def _compute_incoming_picking_count(self):
        for rec in self:
            rec.incoming_picking_count = len(rec.incoming_picking_ids)

    @api.depends('line_ids.qty', 'line_ids.qty_reconciled', 'line_ids.product_id')
    def _compute_totals(self):
        for rec in self:
            rec.total_qty = sum(rec.line_ids.mapped('qty'))
            rec.total_reconciled = sum(rec.line_ids.mapped('qty_reconciled'))
            rec.has_unmapped_lines = any(
                not line.product_id and float_compare(line.qty, line.qty_reconciled, precision_digits=4) > 0
                for line in rec.line_ids
            )

    @api.model
    def _init_pre_putaway_groups(self):
        group_ids = [
            self.env.ref('warehouse_pre_putaway.group_pre_putaway_pda', raise_if_not_found=False),
            self.env.ref('warehouse_pre_putaway.group_pre_putaway_manage', raise_if_not_found=False),
            self.env.ref('warehouse_pre_putaway.group_pre_putaway_config', raise_if_not_found=False),
        ]
        group_manager = self.env.ref('stock.group_stock_manager', raise_if_not_found=False)
        if group_manager and group_manager.users:
            user_cmds = [(4, u.id) for u in group_manager.users]
            for grp in filter(None, group_ids):
                grp.sudo().write({'users': user_cmds})

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('picking_id'):
                raise ValidationError(_('Debes seleccionar la Recepción u Orden de Compra.'))
            loc_id = vals.get('location_id')
            if loc_id:
                loc = self.env['stock.location'].browse(loc_id)
                loc._check_pallet_slot_available(raise_error=True)
            if vals.get('name', _('Nuevo')) == _('Nuevo'):
                vals['name'] = self.env['ir.sequence'].next_by_code('stock.pre.putaway') or _('Nuevo')
        return super().create(vals_list)

    def write(self, vals):
        if 'location_id' in vals and vals['location_id']:
            new_loc = self.env['stock.location'].browse(vals['location_id'])
            for rec in self:
                if rec.state in ('stored', 'partial') and rec.location_id.id != new_loc.id:
                    new_loc._check_pallet_slot_available(exclude_putaway_id=rec.id, raise_error=True)
        return super().write(vals)

    def action_cancel(self):
        for rec in self:
            if rec.state == 'done':
                raise UserError(_('No puedes cancelar una paleta ya conciliada.'))
            if float_compare(rec.total_reconciled, 0.0, precision_digits=4) > 0:
                rec.state = 'done'
            else:
                rec.state = 'cancel'

    def action_close_balance(self):
        self.ensure_one()
        if self.state != 'partial':
            raise UserError(_('Solo aplica a paletas en estado Parcial.'))

        reconciled_lines = self.line_ids.filtered(
            lambda l: float_compare(l.qty_reconciled, 0.0, precision_digits=4) > 0
        )
        if not reconciled_lines:
            raise UserError(_('Esta paleta no tiene cantidades conciliadas; usa Cancelar si fue un error total.'))

        zero_lines = self.line_ids - reconciled_lines
        if zero_lines:
            zero_lines.unlink()

        for line in reconciled_lines:
            line.write({'qty': line.qty_reconciled})

        self.write({'state': 'done'})
        self.message_post(body=Markup(_('Saldo pendiente cerrado manualmente por <b>%s</b>.')) % self.env.user.name)

    def action_revert_reconciliation(self):
        self.ensure_one()
        if self.state not in ('partial', 'done'):
            raise UserError(_('Esta paleta no tiene unidades conciliadas para revertir.'))

        lines_to_revert = self.line_ids.filtered(
            lambda l: l.product_id and float_compare(l.qty_reconciled, 0.0, precision_digits=4) > 0
        )
        if not lines_to_revert:
            raise UserError(_('No hay líneas conciliadas que revertir.'))

        dest_entry = self.picking_id.location_dest_id if self.picking_id else False
        if not dest_entry and self.incoming_picking_ids:
            dest_entry = self.incoming_picking_ids[-1].location_dest_id
        if not dest_entry:
            incoming_type = self.env['stock.picking.type'].sudo().search([
                ('code', '=', 'incoming'),
                ('auto_reconcile_pre_putaway', '=', True),
                ('company_id', '=', self.company_id.id),
            ], limit=1)
            dest_entry = incoming_type.default_location_dest_id if incoming_type else False
        if not dest_entry:
            raise UserError(_('No se pudo determinar la ubicación de Entrada destino.'))

        Quant = self.env['stock.quant'].sudo()
        revert_allocs = []
        for line in lines_to_revert:
            needed = line.qty_reconciled
            quants = Quant.search([
                ('location_id', 'child_of', self.location_id.id),
                ('product_id', '=', line.product_id.id),
                ('quantity', '>', 0),
            ], order='in_date desc, id desc')

            for q in quants:
                free_qty = q.quantity - q.reserved_quantity
                if float_compare(free_qty, 0.0, precision_digits=4) <= 0:
                    continue
                take = min(needed, free_qty)
                revert_allocs.append((line, q.location_id.id, dest_entry.id, line.product_id, q.lot_id.id, q.package_id.id, q.owner_id.id, take))
                needed -= take
                if float_compare(needed, 0.0, precision_digits=4) <= 0:
                    break

            if float_compare(needed, 0.0, precision_digits=4) > 0:
                raise UserError(_(
                    'No hay suficiente stock disponible sin reservar en %s para revertir %s (faltan %g uds).'
                ) % (self.location_id.display_name, line.product_id.display_name, needed))

        PickingType = self.env['stock.picking.type'].sudo()
        internal_type = PickingType.search([
            ('code', '=', 'internal'),
            ('company_id', '=', self.company_id.id),
            ('warehouse_id', '=', self.location_id.warehouse_id.id),
        ], limit=1) or PickingType.search([('code', '=', 'internal'), ('company_id', '=', self.company_id.id)], limit=1)

        rev_picking = self.env['stock.picking'].sudo().create({
            'picking_type_id': internal_type.id,
            'location_id': self.location_id.id,
            'location_dest_id': dest_entry.id,
            'origin': _('%s (Reversión)') % self.name,
            'company_id': self.company_id.id,
        })

        moves_map = {}
        for _line, src_id, dst_id, prod, _lot, _pkg, _own, take in revert_allocs:
            key = (prod.id, src_id, dst_id)
            moves_map.setdefault(key, {'product': prod, 'src_id': src_id, 'dst_id': dst_id, 'qty': 0.0})
            moves_map[key]['qty'] += take

        created_moves = {}
        for key, data in moves_map.items():
            created_moves[key] = self.env['stock.move'].sudo().create({
                'name': data['product'].display_name,
                'picking_id': rev_picking.id,
                'product_id': data['product'].id,
                'product_uom_qty': data['qty'],
                'product_uom': data['product'].uom_id.id,
                'location_id': data['src_id'],
                'location_dest_id': data['dst_id'],
                'company_id': self.company_id.id,
            })

        rev_picking.sudo().action_confirm()
        rev_picking.sudo().move_line_ids.unlink()

        qty_field = 'quantity' if 'quantity' in self.env['stock.move.line']._fields else 'qty_done'
        for _line, src_id, dst_id, prod, lot_id, pkg_id, own_id, take in revert_allocs:
            mv = created_moves[(prod.id, src_id, dst_id)]
            ml_vals = {
                'move_id': mv.id,
                'picking_id': rev_picking.id,
                'product_id': prod.id,
                'product_uom_id': prod.uom_id.id,
                'location_id': src_id,
                'location_dest_id': dst_id,
                'lot_id': lot_id or False,
                'package_id': pkg_id or False,
                'result_package_id': pkg_id or False,
                'owner_id': own_id or False,
                'company_id': self.company_id.id,
                qty_field: take,
            }
            if 'picked' in self.env['stock.move.line']._fields:
                ml_vals['picked'] = True
            self.env['stock.move.line'].sudo().create(ml_vals)

        rev_picking.sudo().button_validate()

        for line in lines_to_revert:
            line.sudo().write({'qty_reconciled': 0.0})

        self.sudo().write({
            'state': 'stored',
            'picking_ids': [(4, rev_picking.id)],
        })
        self.sudo().message_post(
            body=Markup(_('Conciliación revertida mediante traslado <b>%s</b> hacia %s.')) % (
                rev_picking.name, dest_entry.display_name
            )
        )

    def action_view_pickings(self):
        self.ensure_one()
        return {
            'name': _('Traslados de %s') % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'views': [(False, 'tree'), (False, 'form')],
            'view_mode': 'tree,form',
            'domain': [('id', 'in', self.picking_ids.ids)],
        }

    def action_view_incoming_pickings(self):
        self.ensure_one()
        return {
            'name': _('Recepciones de %s') % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'views': [(False, 'tree'), (False, 'form')],
            'view_mode': 'tree,form',
            'domain': [('id', 'in', self.incoming_picking_ids.ids)],
        }

    def action_reconcile_pending(self):
        self.ensure_one()
        if self.state not in ('stored', 'partial'):
            raise UserError(_('Esta paleta no tiene pendientes.'))

        pending_lines = self.line_ids.filtered(
            lambda l: l.product_id and float_compare(l.qty_pending, 0.0, precision_digits=4) > 0
        )
        if not pending_lines:
            raise UserError(_('Asigna primero el producto en las líneas pendientes.'))

        incoming_types = self.env['stock.picking.type'].sudo().search([
            ('code', '=', 'incoming'),
            ('auto_reconcile_pre_putaway', '=', True),
            ('company_id', '=', self.company_id.id),
        ])
        entry_locations = incoming_types.mapped('default_location_dest_id')
        if self.picking_id and self.picking_id.location_dest_id:
            entry_locations |= self.picking_id.location_dest_id
        if not entry_locations:
            raise UserError(_(
                'Ningún tipo de recepción tiene activo "Conciliar pre ubicación al validar".'
            ))

        # Si en recepción en 2 pasos el traslado encadenado reservó el stock en Entrada mientras se mapeaba un producto nuevo, liberarlo
        if self.picking_id:
            open_chained = self.picking_id.move_ids.sudo().mapped('move_dest_ids').filtered(
                lambda m: m.state not in ('done', 'cancel') and m.product_id in pending_lines.mapped('product_id')
            )
            if open_chained:
                open_chained._do_unreserve()

        quants = self.env['stock.quant'].sudo().search([
            ('location_id', 'child_of', entry_locations.ids),
            ('product_id', 'in', pending_lines.mapped('product_id').ids),
            ('quantity', '>', 0),
        ], order='in_date asc, id asc')

        pool = []
        for q in quants:
            free_qty = q.quantity - q.reserved_quantity
            if float_compare(free_qty, 0.0, precision_digits=4) > 0:
                pool.append({
                    'product_id': q.product_id.id,
                    'lot_id': q.lot_id.id,
                    'lot_name': q.lot_id.name or '',
                    'package_id': q.package_id.id,
                    'owner_id': q.owner_id.id,
                    'src_loc_id': q.location_id.id,
                    'available_qty': free_qty,
                })

        if not pool:
            raise UserError(_(
                'Sin stock disponible en entrada (%s) para los productos pendientes.'
            ) % ', '.join(entry_locations.mapped('display_name')))

        created_picking, allocations = self._execute_pallet_transfer(
            pallets=self,
            pool=pool,
            origin_label=_('%s (Conciliación)') % self.name,
            warehouse=incoming_types[0].warehouse_id if incoming_types else False,
            incoming_picking=self.picking_id or None,
        )
        if not created_picking:
            raise UserError(_('Sin coincidencias de stock disponible para mover.'))

        if self.picking_id and self.picking_id.picking_type_id.adjust_chained_putaway_moves:
            self.picking_id._adjust_chained_putaway_moves(allocations)

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Conciliación lista'),
                'message': _('Traslado %s hacia %s.') % (
                    created_picking.name, self.location_id.display_name
                ),
                'type': 'success',
                'sticky': False,
            },
        }

    @api.model
    def _execute_pallet_transfer(self, pallets, pool, origin_label, warehouse=None, incoming_picking=None):
        allocations = []

        for pallet in pallets:
            for line in pallet.line_ids:
                if not line.product_id:
                    continue
                needed = line.qty_pending
                if float_compare(needed, 0.0, precision_digits=4) <= 0:
                    continue

                target_lot = (line.lot_name or '').strip().lower()

                if target_lot:
                    for entry in pool:
                        if entry['product_id'] != line.product_id.id:
                            continue
                        if float_compare(entry['available_qty'], 0.0, precision_digits=4) <= 0:
                            continue
                        if (entry.get('lot_name') or '').strip().lower() != target_lot:
                            continue

                        take = min(needed, entry['available_qty'])
                        allocations.append((
                            pallet, line, entry['src_loc_id'], pallet.location_id.id,
                            line.product_id, entry['lot_id'], entry['package_id'], entry['owner_id'], take,
                        ))
                        entry['available_qty'] -= take
                        needed -= take
                        if float_compare(needed, 0.0, precision_digits=4) <= 0:
                            break

                if float_compare(needed, 0.0, precision_digits=4) > 0:
                    for entry in pool:
                        if entry['product_id'] != line.product_id.id:
                            continue
                        if float_compare(entry['available_qty'], 0.0, precision_digits=4) <= 0:
                            continue

                        take = min(needed, entry['available_qty'])
                        allocations.append((
                            pallet, line, entry['src_loc_id'], pallet.location_id.id,
                            line.product_id, entry['lot_id'], entry['package_id'], entry['owner_id'], take,
                        ))
                        entry['available_qty'] -= take
                        needed -= take
                        if float_compare(needed, 0.0, precision_digits=4) <= 0:
                            break

        if not allocations:
            return False, []

        company = pallets[0].company_id
        PickingType = self.env['stock.picking.type'].sudo()
        type_domain = [('code', '=', 'internal'), ('company_id', '=', company.id)]
        if warehouse:
            type_domain.append(('warehouse_id', '=', warehouse.id))
        internal_type = PickingType.search(type_domain, limit=1)
        if not internal_type:
            internal_type = PickingType.search([('code', '=', 'internal'), ('company_id', '=', company.id)], limit=1)
        if not internal_type:
            raise UserError(_('No existe un tipo de operación de traslado interno.'))

        first_src = allocations[0][2]
        first_dest = allocations[0][3]

        internal_picking = self.env['stock.picking'].sudo().create({
            'picking_type_id': internal_type.id,
            'location_id': first_src,
            'location_dest_id': first_dest,
            'origin': origin_label,
            'company_id': company.id,
        })

        moves_map = {}
        for _pal, _line, src_id, dest_id, product, _lot, _pkg, _own, take in allocations:
            key = (product.id, src_id, dest_id)
            if key not in moves_map:
                moves_map[key] = {
                    'product': product,
                    'src_id': src_id,
                    'dest_id': dest_id,
                    'qty': 0.0,
                }
            moves_map[key]['qty'] += take

        created_moves = {}
        for key, data in moves_map.items():
            mv = self.env['stock.move'].sudo().create({
                'name': data['product'].display_name,
                'picking_id': internal_picking.id,
                'product_id': data['product'].id,
                'product_uom_qty': data['qty'],
                'product_uom': data['product'].uom_id.id,
                'location_id': data['src_id'],
                'location_dest_id': data['dest_id'],
                'company_id': company.id,
            })
            created_moves[key] = mv

        internal_picking.sudo().action_confirm()
        internal_picking.sudo().move_line_ids.unlink()

        qty_field = 'quantity' if 'quantity' in self.env['stock.move.line']._fields else 'qty_done'
        for _pal, _line, src_id, dest_id, product, lot_id, package_id, owner_id, take in allocations:
            mv = created_moves[(product.id, src_id, dest_id)]
            ml_vals = {
                'move_id': mv.id,
                'picking_id': internal_picking.id,
                'product_id': product.id,
                'product_uom_id': product.uom_id.id,
                'location_id': src_id,
                'location_dest_id': dest_id,
                'lot_id': lot_id or False,
                'package_id': package_id or False,
                'result_package_id': package_id or False,
                'owner_id': owner_id or False,
                'company_id': company.id,
                qty_field: take,
            }
            if 'picked' in self.env['stock.move.line']._fields:
                ml_vals['picked'] = True
            self.env['stock.move.line'].sudo().create(ml_vals)

        internal_picking.sudo().button_validate()

        touched_pallets = self.env['stock.pre.putaway'].sudo()
        for pallet, line, _src, _dest, _prod, _lot, _pkg, _own, take in allocations:
            line.sudo().write({'qty_reconciled': line.qty_reconciled + take})
            touched_pallets |= pallet

        for pallet in touched_pallets:
            pallet._compute_totals()
            all_done = all(
                line.product_id and float_compare(line.qty_pending, 0.0, precision_digits=4) <= 0
                for line in pallet.line_ids
            )
            new_state = 'done' if all_done else 'partial'
            write_vals = {
                'state': new_state,
                'picking_ids': [(4, internal_picking.id)],
            }
            if incoming_picking:
                write_vals['incoming_picking_ids'] = [(4, incoming_picking.id)]
                if pallet.picking_id and pallet.picking_id.id != incoming_picking.id and pallet.picking_id.state == 'done':
                    write_vals['picking_id'] = incoming_picking.id
            pallet.sudo().write(write_vals)
            pallet.sudo().message_post(
                body=Markup(_('Conciliada mediante traslado <b>%s</b>.')) % internal_picking.name
            )

        return internal_picking, allocations


class StockPrePutawayLine(models.Model):
    _name = 'stock.pre.putaway.line'
    _description = 'Línea de Paleta Pre Ubicada'

    putaway_id = fields.Many2one(
        'stock.pre.putaway',
        string='Paleta',
        required=True,
        ondelete='cascade',
    )
    product_id = fields.Many2one(
        'product.product',
        string='Producto',
        domain="[('type', 'in', ('product', 'consu'))]",
    )
    lot_name = fields.Char(
        string='Lote (Opcional)',
    )
    temp_barcode = fields.Char(
        string='Código nuevo',
    )
    temp_product_name = fields.Char(
        string='Nombre nuevo',
    )
    display_product = fields.Char(
        string='Producto',
        compute='_compute_display_product',
    )
    qty = fields.Float(
        string='Cantidad',
        required=True,
        default=1.0,
        digits='Product Unit of Measure',
    )
    qty_reconciled = fields.Float(
        string='Conciliado',
        readonly=True,
        default=0.0,
        digits='Product Unit of Measure',
    )
    qty_pending = fields.Float(
        string='Pendiente',
        compute='_compute_qty_pending',
        store=True,
        digits='Product Unit of Measure',
    )

    @api.depends('product_id', 'temp_barcode', 'temp_product_name', 'lot_name')
    def _compute_display_product(self):
        for line in self:
            lot_suffix = f" [Lote: {line.lot_name.strip()}]" if (line.lot_name or '').strip() else ''
            if line.product_id:
                line.display_product = f"{line.product_id.display_name}{lot_suffix}"
            else:
                bc = (line.temp_barcode or '').strip()
                nm = (line.temp_product_name or '').strip()
                if bc and nm and bc != nm:
                    base = _('[NUEVO | %s] %s') % (bc, nm)
                else:
                    base = _('[NUEVO] %s') % (bc or nm)
                line.display_product = f"{base}{lot_suffix}"

    @api.depends('qty', 'qty_reconciled')
    def _compute_qty_pending(self):
        for line in self:
            line.qty_pending = max(0.0, line.qty - line.qty_reconciled)

    def write(self, vals):
        res = super().write(vals)
        if 'product_id' in vals and vals['product_id']:
            Product = self.env['product.product'].sudo()
            for line in self:
                bc = (line.temp_barcode or '').strip()
                if line.product_id and bc and not line.product_id.barcode:
                    duplicate = Product.search_count([('barcode', '=', bc)])
                    if not duplicate:
                        line.product_id.sudo().write({'barcode': bc})
        return res

    @api.constrains('product_id', 'temp_barcode', 'temp_product_name', 'qty')
    def _check_line_validity(self):
        for line in self:
            has_new = bool((line.temp_product_name or '').strip() or (line.temp_barcode or '').strip())
            if not line.product_id and not has_new:
                raise ValidationError(_('Indica un producto, código de barras o nombre.'))
            if float_compare(line.qty, 0.0, precision_digits=4) <= 0:
                raise ValidationError(_('La cantidad debe ser mayor a cero.'))


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    reconciled_putaway_ids = fields.Many2many(
        'stock.pre.putaway',
        'stock_pre_putaway_incoming_picking_rel',
        'picking_id',
        'putaway_id',
        string='Paletas',
        readonly=True,
    )
    reconciled_putaway_count = fields.Integer(
        string='Paletas',
        compute='_compute_reconciled_putaway_count',
    )
    show_pre_putaway_banner = fields.Boolean(
        compute='_compute_pre_putaway_banner',
    )
    pre_putaway_banner_html = fields.Html(
        compute='_compute_pre_putaway_banner',
        sanitize=False,
    )
    orphan_putaway_count = fields.Integer(
        compute='_compute_pre_putaway_banner',
    )

    @api.depends('name', 'origin', 'partner_id')
    @api.depends_context('search_incoming_putaway')
    def _compute_display_name(self):
        super()._compute_display_name()
        if self.env.context.get('search_incoming_putaway'):
            for picking in self:
                parts = [picking.name]
                if picking.origin:
                    parts.append(f"OC: {picking.origin}")
                if picking.partner_id:
                    parts.append(picking.partner_id.name)
                picking.display_name = ' — '.join(parts)

    @api.model
    def _name_search(self, name, domain=None, operator='ilike', limit=None, order=None):
        if self.env.context.get('search_incoming_putaway') and name:
            domain = list(domain or [])
            extra_domain = [
                '|', '|',
                ('name', operator, name),
                ('origin', operator, name),
                ('partner_id.name', operator, name),
            ]
            return self._search(domain + extra_domain, limit=limit, order=order)
        return super()._name_search(name, domain=domain, operator=operator, limit=limit, order=order)

    @api.depends('reconciled_putaway_ids')
    def _compute_reconciled_putaway_count(self):
        for picking in self:
            picking.reconciled_putaway_count = len(picking.reconciled_putaway_ids)

    def _get_backorder_chain_ids(self):
        """Devuelve los IDs de esta recepción y todas sus recepciones origen en cadena de backorder."""
        self.ensure_one()
        ids = []
        seen = set()
        curr = self
        while curr and curr.id not in seen:
            seen.add(curr.id)
            ids.append(curr.id)
            curr = curr.backorder_id
        return ids

    def _get_candidate_pallets(self):
        """Obtiene paletas pendientes vinculadas a esta recepción o a sus recepciones origen (backorders)."""
        self.ensure_one()
        chain_ids = self._get_backorder_chain_ids()
        pallets = self.env['stock.pre.putaway'].sudo().search([
            ('picking_id', 'in', chain_ids),
            ('state', 'in', ('stored', 'partial')),
        ], order='create_date asc, id asc')

        if not pallets:
            return pallets

        direct = pallets.filtered(lambda p: p.picking_id.id == self.id)
        inherited = pallets - direct
        ordered = direct | inherited

        ref_tokens = [
            t.strip().lower()
            for t in (self.origin or '', self.name or '')
            if t and t.strip()
        ]
        if not ref_tokens:
            return ordered

        matched = ordered.filtered(
            lambda p: (p.invoice_ref or '').strip()
            and any((p.invoice_ref or '').strip().lower() in tok or tok in (p.invoice_ref or '').strip().lower() for tok in ref_tokens)
        )
        if matched:
            return matched | (ordered - matched)
        return ordered

    def _get_orphan_cancelled_pallets(self):
        """Busca paletas pendientes en rack cuyo documento original fue cancelado para el mismo proveedor."""
        self.ensure_one()
        if (
            self.picking_type_code != 'incoming'
            or not self.picking_type_id.auto_reconcile_pre_putaway
            or self.state in ('done', 'cancel')
            or not self.partner_id
        ):
            return self.env['stock.pre.putaway']

        comm_partner = self.partner_id.commercial_partner_id or self.partner_id
        return self.env['stock.pre.putaway'].sudo().search([
            ('state', 'in', ('stored', 'partial')),
            ('picking_id.state', '=', 'cancel'),
            ('commercial_partner_id', '=', comm_partner.id),
            ('company_id', '=', self.company_id.id),
        ], order='create_date asc, id asc')

    def action_claim_cancelled_partner_pallets(self):
        self.ensure_one()
        if not self.env.user.has_group('warehouse_pre_putaway.group_pre_putaway_manage'):
            raise AccessError(_('Sin permiso para reasignar paletas.'))

        orphans = self._get_orphan_cancelled_pallets()
        if not orphans:
            raise UserError(_('No hay paletas pendientes de recepciones canceladas para este proveedor.'))

        count = len(orphans)
        for pal in orphans:
            old_name = pal.picking_id.display_name
            pal.sudo().write({'picking_id': self.id})
            pal.sudo().message_post(
                body=Markup(_('Reasignada desde recepción cancelada <b>%s</b> hacia <b>%s</b> por %s.')) % (
                    old_name, self.name, self.env.user.name
                )
            )

        self.sudo().message_post(
            body=Markup(_('Se vincularon <b>%d paleta(s)</b> provenientes de recepciones canceladas.')) % count
        )
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Paletas vinculadas'),
                'message': _('%d paleta(s) asociadas a %s.') % (count, self.name),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def _get_incoming_qty_by_product(self):
        """
        En Odoo 17, si el operador usó la app de Código de Barras (al menos una línea con picked=True),
        solo se validarán esas líneas pistoleadas; las no pistoleadas quedan en quantity>0 con picked=False.
        """
        self.ensure_one()
        MoveLine = self.env['stock.move.line']
        qty_field = 'quantity' if 'quantity' in MoveLine._fields else 'qty_done'
        has_picked_field = 'picked' in MoveLine._fields
        by_prod = {}

        active_lines = self.move_line_ids.filtered(
            lambda l: l.state != 'cancel' and float_compare(getattr(l, qty_field, 0.0), 0.0, precision_digits=4) > 0
        )
        if has_picked_field and any(l.picked for l in active_lines):
            effective_lines = active_lines.filtered(lambda l: l.picked)
        else:
            effective_lines = active_lines

        if effective_lines:
            for ml in effective_lines:
                by_prod[ml.product_id.id] = by_prod.get(ml.product_id.id, 0.0) + getattr(ml, qty_field, 0.0)
        else:
            for mv in self.move_ids.filtered(lambda m: m.state not in ('done', 'cancel')):
                by_prod[mv.product_id.id] = by_prod.get(mv.product_id.id, 0.0) + mv.product_uom_qty
        return by_prod

    @api.depends('state', 'picking_type_id', 'partner_id', 'move_ids.product_uom_qty', 'move_line_ids.quantity')
    def _compute_pre_putaway_banner(self):
        for picking in self:
            if (
                picking.picking_type_code != 'incoming'
                or not picking.picking_type_id.auto_reconcile_pre_putaway
                or picking.state in ('done', 'cancel')
            ):
                picking.show_pre_putaway_banner = False
                picking.pre_putaway_banner_html = False
                picking.orphan_putaway_count = 0
                continue

            orphans = picking._get_orphan_cancelled_pallets()
            picking.orphan_putaway_count = len(orphans)

            pallets = picking._get_candidate_pallets()
            if not pallets:
                picking.show_pre_putaway_banner = False
                picking.pre_putaway_banner_html = False
                continue

            total_pallets = len(pallets)
            total_units = sum(sum(l.qty_pending for l in p.line_ids) for p in pallets)
            racks = ', '.join(sorted(set(p.location_id.name for p in pallets)))
            unmapped_count = sum(1 for p in pallets if p.has_unmapped_lines)

            unmapped_badge = ''
            if unmapped_count:
                unmapped_badge = Markup(
                    '<span class="badge bg-warning text-dark ms-2">'
                    '<i class="fa fa-exclamation-circle me-1"></i>%d con prod. nuevo sin asignar'
                    '</span>'
                ) % unmapped_count

            picking.show_pre_putaway_banner = True
            picking.pre_putaway_banner_html = Markup("""
                <div class="alert alert-info py-2 px-3 mb-2 d-flex align-items-center justify-content-between flex-wrap gap-2">
                    <div>
                        <i class="fa fa-cubes me-2"></i>
                        <strong>Pre Ubicación:</strong> %d paleta(s) en rack (%s) con <strong>%g uds</strong> vinculadas a esta recepción.%s
                    </div>
                </div>
            """) % (total_pallets, racks, total_units, unmapped_badge)

    def action_view_reconciled_putaways(self):
        self.ensure_one()
        return {
            'name': _('Paletas de %s') % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'stock.pre.putaway',
            'views': [(False, 'tree'), (False, 'form')],
            'view_mode': 'tree,form',
            'domain': [('id', 'in', self.reconciled_putaway_ids.ids)],
        }

    def _build_discrepancy_lines(self):
        self.ensure_one()
        pallets = self._get_candidate_pallets()
        if not pallets:
            return []

        rack_by_prod = {}
        unmapped_items = []
        for p in pallets:
            for l in p.line_ids:
                if float_compare(l.qty_pending, 0.0, precision_digits=4) <= 0:
                    continue
                if l.product_id:
                    rack_by_prod[l.product_id.id] = rack_by_prod.get(l.product_id.id, 0.0) + l.qty_pending
                else:
                    unmapped_items.append((l.display_product, l.qty_pending))

        rec_by_prod = self._get_incoming_qty_by_product()
        all_prod_ids = set(rack_by_prod.keys()) | set(rec_by_prod.keys())

        diffs = []
        Product = self.env['product.product'].sudo()
        for pid in all_prod_ids:
            r_qty = rack_by_prod.get(pid, 0.0)
            i_qty = rec_by_prod.get(pid, 0.0)
            if float_compare(r_qty, i_qty, precision_digits=4) != 0:
                prod = Product.browse(pid)
                diffs.append({
                    'product_name': prod.display_name,
                    'rack_qty': r_qty,
                    'receipt_qty': i_qty,
                    'diff_qty': i_qty - r_qty,
                })

        for label, u_qty in unmapped_items:
            diffs.append({
                'product_name': label,
                'rack_qty': u_qty,
                'receipt_qty': 0.0,
                'diff_qty': -u_qty,
            })

        return diffs

    def button_validate(self):
        # Nota de diseño: NO bloqueamos traslados internos estándar de Odoo para evitar choques con otras áreas.
        if not self.env.context.get('skip_pre_putaway_discrepancy_check') and len(self) == 1:
            picking = self
            if (
                picking.picking_type_code == 'incoming'
                and picking.picking_type_id.auto_reconcile_pre_putaway
                and picking.picking_type_id.warn_pre_putaway_discrepancy
            ):
                diffs = picking._build_discrepancy_lines()
                if diffs:
                    wiz = self.env['stock.pre.putaway.confirm.wizard'].create({
                        'picking_id': picking.id,
                        'line_ids': [(0, 0, d) for d in diffs],
                    })
                    return {
                        'name': _('Discrepancia con Pre Ubicación'),
                        'type': 'ir.actions.act_window',
                        'res_model': 'stock.pre.putaway.confirm.wizard',
                        'res_id': wiz.id,
                        'views': [[False, 'form']],
                        'view_mode': 'form',
                        'target': 'new',
                    }

        for picking in self.filtered(lambda p: p.picking_type_code == 'outgoing'):
            picking._run_pre_putaway_return_reversal()

        res = super().button_validate()

        for picking in self.filtered(
            lambda p: p.state == 'done'
            and p.picking_type_code == 'incoming'
            and p.picking_type_id.auto_reconcile_pre_putaway
        ):
            picking._run_pre_putaway_reconciliation()

        return res

    def _run_pre_putaway_return_reversal(self):
        """Devuelve al instante el stock del Rack a Entrada (filtrando por lote si aplica) para poder validar la devolución."""
        self.ensure_one()
        origin_pickings = self.move_ids.sudo().mapped('origin_returned_move_id.picking_id').filtered(
            lambda p: p.reconciled_putaway_ids
        )
        if not origin_pickings:
            return

        open_chained = origin_pickings.mapped('move_ids.move_dest_ids').filtered(
            lambda m: m.state not in ('done', 'cancel')
        )
        if open_chained:
            open_chained.sudo()._do_unreserve()

        candidate_pallets = origin_pickings.mapped('reconciled_putaway_ids').sorted(
            key=lambda p: (p.create_date, p.id), reverse=True
        )
        if not candidate_pallets:
            return

        # Capturar lotes solicitados antes de liberar reservas
        target_lots_by_prod = {}
        for ml in self.move_line_ids.sudo():
            if ml.lot_id:
                target_lots_by_prod.setdefault(ml.product_id.id, set()).add(ml.lot_id.id)

        self.sudo().do_unreserve()

        qty_field = 'quantity' if 'quantity' in self.env['stock.move.line']._fields else 'qty_done'
        return_needs = []
        for mv in self.move_ids.sudo().filtered(lambda m: m.state not in ('done', 'cancel')):
            if float_compare(mv.product_uom_qty, 0.0, precision_digits=4) > 0:
                return_needs.append({
                    'product': mv.product_id,
                    'src_loc': mv.location_id,
                    'qty': mv.product_uom_qty,
                })

        if not return_needs:
            return

        Quant = self.env['stock.quant'].sudo()
        rev_allocations = []

        for item in return_needs:
            prod = item['product']
            entry_loc = item['src_loc']
            needed = item['qty']
            target_lot_ids = target_lots_by_prod.get(prod.id, set())

            entry_quants = Quant.search([
                ('location_id', 'child_of', entry_loc.id),
                ('product_id', '=', prod.id),
                ('quantity', '>', 0),
            ])
            entry_free = sum(max(0.0, q.quantity - q.reserved_quantity) for q in entry_quants)
            pull_from_rack = max(0.0, needed - entry_free)
            if float_compare(pull_from_rack, 0.0, precision_digits=4) <= 0:
                continue

            for pallet in candidate_pallets:
                if float_compare(pull_from_rack, 0.0, precision_digits=4) <= 0:
                    break
                for line in pallet.line_ids:
                    if line.product_id.id != prod.id:
                        continue
                    if float_compare(line.qty_reconciled, 0.0, precision_digits=4) <= 0:
                        continue

                    can_revert = min(pull_from_rack, line.qty_reconciled)
                    rack_quants = Quant.search([
                        ('location_id', 'child_of', pallet.location_id.id),
                        ('product_id', '=', prod.id),
                        ('quantity', '>', 0),
                    ], order='in_date desc, id desc')

                    if target_lot_ids:
                        matching_q = rack_quants.filtered(lambda q: q.lot_id.id in target_lot_ids)
                        other_q = rack_quants - matching_q
                        rack_quants = matching_q | other_q

                    for rq in rack_quants:
                        rq_free = rq.quantity - rq.reserved_quantity
                        if float_compare(rq_free, 0.0, precision_digits=4) <= 0:
                            continue
                        take = min(can_revert, rq_free)
                        rev_allocations.append((
                            pallet, line, rq.location_id.id, entry_loc.id,
                            prod, rq.lot_id.id, rq.package_id.id, rq.owner_id.id, take,
                        ))
                        can_revert -= take
                        pull_from_rack -= take
                        if float_compare(can_revert, 0.0, precision_digits=4) <= 0:
                            break

        if not rev_allocations:
            self.sudo().action_assign()
            return

        PickingType = self.env['stock.picking.type'].sudo()
        internal_type = PickingType.search([
            ('code', '=', 'internal'),
            ('company_id', '=', self.company_id.id),
            ('warehouse_id', '=', self.picking_type_id.warehouse_id.id),
        ], limit=1) or PickingType.search([('code', '=', 'internal'), ('company_id', '=', self.company_id.id)], limit=1)

        rev_picking = self.env['stock.picking'].sudo().create({
            'picking_type_id': internal_type.id,
            'location_id': rev_allocations[0][2],
            'location_dest_id': rev_allocations[0][3],
            'origin': _('%s (Reversión por Devolución)') % self.name,
            'company_id': self.company_id.id,
        })

        moves_map = {}
        for _pal, _line, src_id, dst_id, prod, _lot, _pkg, _own, take in rev_allocations:
            key = (prod.id, src_id, dst_id)
            moves_map.setdefault(key, {'product': prod, 'src_id': src_id, 'dst_id': dst_id, 'qty': 0.0})
            moves_map[key]['qty'] += take

        created_moves = {}
        for key, data in moves_map.items():
            created_moves[key] = self.env['stock.move'].sudo().create({
                'name': data['product'].display_name,
                'picking_id': rev_picking.id,
                'product_id': data['product'].id,
                'product_uom_qty': data['qty'],
                'product_uom': data['product'].uom_id.id,
                'location_id': data['src_id'],
                'location_dest_id': data['dst_id'],
                'company_id': self.company_id.id,
            })

        rev_picking.sudo().action_confirm()
        rev_picking.sudo().move_line_ids.unlink()

        for _pal, _line, src_id, dst_id, prod, lot_id, pkg_id, own_id, take in rev_allocations:
            mv = created_moves[(prod.id, src_id, dst_id)]
            ml_vals = {
                'move_id': mv.id,
                'picking_id': rev_picking.id,
                'product_id': prod.id,
                'product_uom_id': prod.uom_id.id,
                'location_id': src_id,
                'location_dest_id': dst_id,
                'lot_id': lot_id or False,
                'package_id': pkg_id or False,
                'result_package_id': pkg_id or False,
                'owner_id': own_id or False,
                'company_id': self.company_id.id,
                qty_field: take,
            }
            if 'picked' in self.env['stock.move.line']._fields:
                ml_vals['picked'] = True
            self.env['stock.move.line'].sudo().create(ml_vals)

        rev_picking.sudo().button_validate()

        touched = self.env['stock.pre.putaway'].sudo()
        for pallet, line, _src, _dst, _prod, _lot, _pkg, _own, take in rev_allocations:
            new_rec = max(0.0, line.qty_reconciled - take)
            line_vals = {'qty_reconciled': new_rec}
            # En devolución parcial, ajustar qty de la línea para que lo devuelto no figure como pendiente por subir
            if float_compare(new_rec, 0.0, precision_digits=4) > 0:
                line_vals['qty'] = max(new_rec, line.qty - take)
            line.sudo().write(line_vals)
            touched |= pallet

        for pallet in touched:
            pallet._compute_totals()
            if float_compare(pallet.total_reconciled, 0.0, precision_digits=4) <= 0:
                new_state = 'stored'
            elif all(
                l.product_id and float_compare(l.qty_pending, 0.0, precision_digits=4) <= 0
                for l in pallet.line_ids
            ):
                new_state = 'done'
            else:
                new_state = 'partial'
            pallet.sudo().write({
                'state': new_state,
                'picking_ids': [(4, rev_picking.id)],
            })
            pallet.sudo().message_post(
                body=Markup(_('Stock devuelto desde rack (%s) por devolución <b>%s</b>.')) % (rev_picking.name, self.name)
            )

        self.sudo().action_assign()

        self.sudo().message_post(
            body=Markup(_('Pre Ubicación: stock devuelto desde rack mediante <b>%s</b> para procesar la devolución.')) % rev_picking.name
        )

    def _adjust_chained_putaway_moves(self, allocations):
        self.ensure_one()
        dest_moves = self.move_ids.sudo().mapped('move_dest_ids').filtered(
            lambda m: m.state not in ('done', 'cancel')
        )
        if not dest_moves:
            return

        qty_by_product = {}
        for _pal, _line, _src, _dest, product, _lot, _pkg, _own, take in allocations:
            qty_by_product[product.id] = qty_by_product.get(product.id, 0.0) + take

        dest_moves._do_unreserve()

        moves_to_cancel = self.env['stock.move'].sudo()
        moves_to_reassign = self.env['stock.move'].sudo()

        for mv in dest_moves:
            consumed = qty_by_product.get(mv.product_id.id, 0.0)
            if float_compare(consumed, 0.0, precision_digits=4) <= 0:
                continue

            used = min(mv.product_uom_qty, consumed)
            qty_by_product[mv.product_id.id] -= used
            remaining = mv.product_uom_qty - used

            if float_compare(remaining, 0.0, precision_digits=4) <= 0:
                moves_to_cancel |= mv
            else:
                mv.write({'product_uom_qty': remaining})
                moves_to_reassign |= mv

        if moves_to_cancel:
            moves_to_cancel._action_cancel()
        if moves_to_reassign:
            moves_to_reassign._action_assign()

    def _run_pre_putaway_reconciliation(self):
        self.ensure_one()
        pallets = self._get_candidate_pallets()
        if not pallets:
            return

        qty_field = 'quantity' if 'quantity' in self.env['stock.move.line']._fields else 'qty_done'
        pool = []
        for ml in self.move_line_ids.sudo().filtered(lambda l: l.state == 'done'):
            qty_val = getattr(ml, qty_field, 0.0)
            if float_compare(qty_val, 0.0, precision_digits=4) > 0:
                pool.append({
                    'product_id': ml.product_id.id,
                    'lot_id': ml.lot_id.id,
                    'lot_name': ml.lot_id.name or '',
                    'package_id': ml.result_package_id.id,
                    'owner_id': ml.owner_id.id,
                    'src_loc_id': ml.location_dest_id.id,
                    'available_qty': qty_val,
                })

        if not pool:
            return

        created_picking, allocations = self.env['stock.pre.putaway']._execute_pallet_transfer(
            pallets=pallets,
            pool=pool,
            origin_label=_('%s (Pre Ubicación)') % self.name,
            warehouse=self.picking_type_id.warehouse_id,
            incoming_picking=self,
        )
        if created_picking:
            if self.picking_type_id.adjust_chained_putaway_moves:
                self._adjust_chained_putaway_moves(allocations)
            self.sudo().message_post(
                body=Markup(_('Paletas conciliadas mediante <b>%s</b>.')) % created_picking.name
            )


class StockReturnPicking(models.TransientModel):
    _inherit = 'stock.return.picking'

    def create_returns(self):
        res = super().create_returns()
        new_picking_id = res.get('res_id')
        if new_picking_id:
            new_picking = self.env['stock.picking'].browse(new_picking_id).exists()
            if new_picking and new_picking.picking_type_code == 'outgoing':
                new_picking._run_pre_putaway_return_reversal()
        return res


class StockPrePutawayConfirmWizard(models.TransientModel):
    _name = 'stock.pre.putaway.confirm.wizard'
    _description = 'Confirmación de Discrepancia en Pre Ubicación'

    picking_id = fields.Many2one('stock.picking', string='Recepción', required=True, readonly=True)
    line_ids = fields.One2many('stock.pre.putaway.confirm.wizard.line', 'wizard_id', string='Diferencias', readonly=True)

    def action_confirm_validate(self):
        self.ensure_one()
        return self.picking_id.with_context(skip_pre_putaway_discrepancy_check=True).button_validate()


class StockPrePutawayConfirmWizardLine(models.TransientModel):
    _name = 'stock.pre.putaway.confirm.wizard.line'
    _description = 'Línea de Discrepancia en Pre Ubicación'

    wizard_id = fields.Many2one('stock.pre.putaway.confirm.wizard', required=True, ondelete='cascade')
    product_name = fields.Char(string='Producto', readonly=True)
    rack_qty = fields.Float(string='En Rack', readonly=True, digits='Product Unit of Measure')
    receipt_qty = fields.Float(string='En Recepción', readonly=True, digits='Product Unit of Measure')
    diff_qty = fields.Float(string='Diferencia', readonly=True, digits='Product Unit of Measure')


class StockPrePutawayPda(models.TransientModel):
    _name = 'stock.pre.putaway.pda'
    _description = 'PDA Pre Ubicación'
    _rec_name = 'display_title'

    display_title = fields.Char(default='Pre Ubicación', readonly=True)

    show_extra_fields = fields.Boolean(
        string='Más datos',
        default=False,
    )
    picking_id = fields.Many2one(
        'stock.picking',
        string='Recepción / Orden de Compra',
        domain="[('picking_type_code', '=', 'incoming'), ('picking_type_id.auto_reconcile_pre_putaway', '=', True), ('state', 'not in', ('done', 'cancel'))]",
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Proveedor',
        related='picking_id.partner_id',
        readonly=True,
    )
    picking_summary_html = fields.Html(
        string='Resumen de recepción',
        compute='_compute_picking_summary_html',
        sanitize=False,
    )
    invoice_ref = fields.Char(
        string='Factura / Guía',
    )
    location_id = fields.Many2one(
        'stock.location',
        string='Ubicación',
        domain="[('allow_pallet_putaway', '=', True), ('usage', '=', 'internal'), ('is_pallet_slot_free', '=', True)]",
    )
    is_new_product = fields.Boolean(
        string='Prod. nuevo',
        default=False,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Producto',
        domain="[('type', 'in', ('product', 'consu'))]",
    )
    lot_name = fields.Char(
        string='Lote',
    )
    temp_barcode = fields.Char(
        string='Código de barras',
    )
    temp_product_name = fields.Char(
        string='Nombre',
    )
    qty = fields.Float(
        string='Cant.',
        default=1.0,
        digits='Product Unit of Measure',
    )
    line_ids = fields.One2many(
        'stock.pre.putaway.pda.line',
        'wizard_id',
        string='Productos',
    )
    session_history_html = fields.Html(
        string='Sesión',
        readonly=True,
        sanitize=False,
    )

    @api.depends('picking_id')
    def _compute_picking_summary_html(self):
        for wiz in self:
            if not wiz.picking_id:
                wiz.picking_summary_html = False
                continue

            existing = wiz.picking_id._get_candidate_pallets()
            existing_count = len(existing)
            existing_units = sum(sum(l.qty_pending for l in p.line_ids) for p in existing)
            expected_lines = len(wiz.picking_id.move_ids.filtered(lambda m: m.state not in ('cancel',)))

            if existing_count:
                racks = ', '.join(sorted(set(p.location_id.name for p in existing)))
                status_badge = Markup(
                    '<span class="badge bg-info text-dark">'
                    '<i class="fa fa-cubes me-1"></i>%d paleta(s) ya en rack (%s) · %g uds'
                    '</span>'
                ) % (existing_count, racks, existing_units)
            else:
                status_badge = Markup(
                    '<span class="badge bg-light text-muted border">'
                    'Sin paletas previas en rack · %d producto(s) en orden'
                    '</span>'
                ) % expected_lines

            partner_part = ''
            if wiz.picking_id.partner_id:
                partner_part = Markup(
                    '<div class="small text-muted mb-1"><i class="fa fa-truck me-1"></i><strong>%s</strong></div>'
                ) % wiz.picking_id.partner_id.name

            wiz.picking_summary_html = Markup(
                '<div class="mt-2 p-2 rounded bg-light border">%s<div>%s</div></div>'
            ) % (partner_part, status_badge)

    def _reload_pda_view(self):
        view_id = self.env.ref('warehouse_pre_putaway.view_stock_pre_putaway_pda_form').id
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'stock.pre.putaway.pda',
            'res_id': self.id,
            'views': [[view_id, 'form']],
            'view_mode': 'form',
            'target': 'inline',
        }

    @api.onchange('location_id')
    def _onchange_location_id(self):
        if not self.location_id:
            return
        is_valid, error_msg = self.location_id._check_pallet_slot_available(raise_error=False)
        if not is_valid:
            self.location_id = False
            return {
                'warning': {
                    'title': _('Ubicación no disponible'),
                    'message': error_msg,
                }
            }

    @api.onchange('is_new_product')
    def _onchange_is_new_product(self):
        if self.is_new_product:
            self.product_id = False
        else:
            self.temp_barcode = False
            self.temp_product_name = False

    def action_open_empty_pallet_locations(self):
        self.ensure_one()
        view_id = self.env.ref('warehouse_pre_putaway.view_stock_location_pallet_status_tree').id
        return {
            'name': _('Huecos Vacíos'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.location',
            'views': [[view_id, 'tree']],
            'view_mode': 'tree',
            'target': 'new',
            'domain': [('allow_pallet_putaway', '=', True), ('usage', '=', 'internal')],
            'context': {
                'search_default_filter_is_pallet_slot_free': 1,
                'pda_wizard_id': self.id,
            },
        }

    def action_clear_pda(self):
        self.ensure_one()
        self.line_ids.unlink()
        self.write({
            'location_id': False,
            'product_id': False,
            'lot_name': False,
            'temp_barcode': False,
            'temp_product_name': False,
            'is_new_product': False,
            'qty': 1.0,
        })
        return self._reload_pda_view()

    def _prepare_current_input_line(self):
        has_prod = bool(self.product_id)
        bc = (self.temp_barcode or '').strip()
        nm = (self.temp_product_name or '').strip()
        has_new = bool(bc or nm)
        if not has_prod and not has_new:
            return None

        if float_compare(self.qty, 0.0, precision_digits=4) <= 0:
            raise UserError(_('La cantidad debe ser mayor a cero.'))

        return {
            'product_id': self.product_id.id if has_prod else False,
            'lot_name': (self.lot_name or '').strip() or False,
            'temp_barcode': bc if not has_prod else False,
            'temp_product_name': (nm or bc) if not has_prod else False,
            'qty': self.qty,
        }

    def _append_current_input_to_lines(self):
        line_vals = self._prepare_current_input_line()
        if not line_vals:
            return False

        lot_key = (line_vals['lot_name'] or '').lower()
        if line_vals['product_id']:
            existing = self.line_ids.filtered(
                lambda l: l.product_id.id == line_vals['product_id']
                and (l.lot_name or '').strip().lower() == lot_key
            )[:1]
        else:
            existing = self.line_ids.filtered(
                lambda l: not l.product_id
                and (l.lot_name or '').strip().lower() == lot_key
                and (l.temp_barcode or '').strip().lower() == (line_vals['temp_barcode'] or '').lower()
                and (l.temp_product_name or '').strip().lower() == (line_vals['temp_product_name'] or '').lower()
            )[:1]

        if existing:
            existing.qty += line_vals['qty']
        else:
            line_vals['wizard_id'] = self.id
            self.env['stock.pre.putaway.pda.line'].create(line_vals)

        self.write({
            'product_id': False,
            'lot_name': False,
            'temp_barcode': False,
            'temp_product_name': False,
            'is_new_product': False,
            'qty': 1.0,
        })
        return True

    def action_add_line(self):
        self.ensure_one()
        if not self._append_current_input_to_lines():
            raise UserError(_('Selecciona o escanea un producto antes de agregar.'))
        return self._reload_pda_view()

    def _append_session_pallet(self, pallet):
        now_local = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        time_str = now_local.strftime('%H:%M')
        items_summary = ', '.join(
            f"{l.display_product} ({l.qty:g})" for l in pallet.line_ids
        )
        ref_label = pallet.picking_id.name
        if pallet.picking_id.origin:
            ref_label = f"{ref_label} ({pallet.picking_id.origin})"

        new_row = Markup("""
            <tr>
                <td class="text-muted small text-nowrap">%s</td>
                <td class="fw-bold text-primary text-nowrap">%s<div class="small text-muted fw-normal">%s</div></td>
                <td><span class="badge bg-success">%s</span></td>
                <td class="small text-dark">%s</td>
            </tr>
        """) % (time_str, pallet.name, ref_label, pallet.location_id.display_name, items_summary)

        existing = self.session_history_html or ''
        marker_start = '<!-- PALLET_ROWS_START -->'
        marker_end = '<!-- PALLET_ROWS_END -->'
        if marker_start in existing and marker_end in existing:
            prev_rows = existing.split(marker_start)[1].split(marker_end)[0]
            rows_block = new_row + Markup(prev_rows)
        else:
            rows_block = new_row

        return Markup("""
            <div class="mt-3 pt-2 border-top">
                <div class="small fw-bold text-muted text-uppercase mb-2">
                    <i class="fa fa-cubes me-1"></i> Guardadas en sesión
                </div>
                <div class="table-responsive">
                    <table class="table table-sm align-middle mb-0">
                        <thead class="table-light small text-muted">
                            <tr>
                                <th>Hora</th>
                                <th>Paleta / Doc.</th>
                                <th>Rack</th>
                                <th>Detalle</th>
                            </tr>
                        </thead>
                        <tbody>
                            <!-- PALLET_ROWS_START -->%s<!-- PALLET_ROWS_END -->
                        </tbody>
                    </table>
                </div>
            </div>
        """) % rows_block

    def action_save_pallet(self):
        self.ensure_one()
        if not self.env.user.has_group('warehouse_pre_putaway.group_pre_putaway_pda'):
            raise AccessError(_('Sin permiso para registrar paletas.'))

        if not self.picking_id:
            raise UserError(_('Selecciona o escanea la Recepción / Orden de Compra.'))

        if not self.location_id:
            raise UserError(_('Selecciona o escanea la ubicación.'))

        self.location_id._check_pallet_slot_available(raise_error=True)

        self._append_current_input_to_lines()

        if not self.line_ids:
            raise UserError(_('Agrega al menos un producto y su cantidad.'))

        putaway_lines = [
            (0, 0, {
                'product_id': l.product_id.id or False,
                'lot_name': l.lot_name or False,
                'temp_barcode': l.temp_barcode or False,
                'temp_product_name': l.temp_product_name or False,
                'qty': l.qty,
            })
            for l in self.line_ids
        ]

        pallet = self.env['stock.pre.putaway'].create({
            'picking_id': self.picking_id.id,
            'invoice_ref': (self.invoice_ref or '').strip() or False,
            'location_id': self.location_id.id,
            'user_id': self.env.user.id,
            'company_id': self.location_id.company_id.id or self.env.company.id,
            'line_ids': putaway_lines,
        })

        updated_history = self._append_session_pallet(pallet)
        saved_loc_name = self.location_id.display_name

        self.line_ids.unlink()
        self.write({
            'location_id': False,
            'product_id': False,
            'lot_name': False,
            'temp_barcode': False,
            'temp_product_name': False,
            'is_new_product': False,
            'qty': 1.0,
            'session_history_html': updated_history,
        })

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Paleta %s guardada') % pallet.name,
                'message': _('Rack: %s') % saved_loc_name,
                'type': 'success',
                'sticky': False,
                'next': self._reload_pda_view(),
            },
        }


class StockPrePutawayPdaLine(models.TransientModel):
    _name = 'stock.pre.putaway.pda.line'
    _description = 'Línea PDA Pre Ubicación'

    wizard_id = fields.Many2one('stock.pre.putaway.pda', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string='Producto')
    lot_name = fields.Char(string='Lote')
    temp_barcode = fields.Char(string='Código')
    temp_product_name = fields.Char(string='Nombre')
    display_product = fields.Char(string='Producto', compute='_compute_display_product')
    qty = fields.Float(string='Cant.', required=True, digits='Product Unit of Measure')

    @api.depends('product_id', 'temp_barcode', 'temp_product_name', 'lot_name')
    def _compute_display_product(self):
        for line in self:
            lot_suffix = f" [Lote: {line.lot_name.strip()}]" if (line.lot_name or '').strip() else ''
            if line.product_id:
                line.display_product = f"{line.product_id.display_name}{lot_suffix}"
            else:
                bc = (line.temp_barcode or '').strip()
                nm = (line.temp_product_name or '').strip()
                if bc and nm and bc != nm:
                    base = _('[NUEVO | %s] %s') % (bc, nm)
                else:
                    base = _('[NUEVO] %s') % (bc or nm)
                line.display_product = f"{base}{lot_suffix}"


class ResUsers(models.Model):
    _inherit = 'res.users'

    perm_pre_putaway_pda = fields.Boolean(
        string='PDA: Registrar paletas',
        compute='_compute_pre_putaway_permissions',
        inverse='_inverse_perm_pre_putaway_pda',
    )
    perm_pre_putaway_manage = fields.Boolean(
        string='Gestionar paletas y conciliar',
        compute='_compute_pre_putaway_permissions',
        inverse='_inverse_perm_pre_putaway_manage',
    )
    perm_pre_putaway_config = fields.Boolean(
        string='Configurar ubicaciones y recepciones',
        compute='_compute_pre_putaway_permissions',
        inverse='_inverse_perm_pre_putaway_config',
    )

    @api.depends('groups_id')
    def _compute_pre_putaway_permissions(self):
        g_pda = self.env.ref('warehouse_pre_putaway.group_pre_putaway_pda', raise_if_not_found=False)
        g_mng = self.env.ref('warehouse_pre_putaway.group_pre_putaway_manage', raise_if_not_found=False)
        g_cfg = self.env.ref('warehouse_pre_putaway.group_pre_putaway_config', raise_if_not_found=False)
        for user in self:
            ug = user.groups_id
            user.perm_pre_putaway_pda = bool(g_pda and g_pda in ug)
            user.perm_pre_putaway_manage = bool(g_mng and g_mng in ug)
            user.perm_pre_putaway_config = bool(g_cfg and g_cfg in ug)

    def _set_pre_putaway_group(self, xmlid, enabled):
        if not self.env.su and not self.env.user.has_group('stock.group_stock_manager'):
            raise AccessError(_('Solo un Administrador de Inventario puede asignar estos permisos.'))
        group = self.env.ref(xmlid, raise_if_not_found=False)
        if not group:
            return
        cmd = (4, group.id) if enabled else (3, group.id)
        for user in self:
            user.sudo().write({'groups_id': [cmd]})

    def _inverse_perm_pre_putaway_pda(self):
        for user in self:
            user._set_pre_putaway_group('warehouse_pre_putaway.group_pre_putaway_pda', user.perm_pre_putaway_pda)

    def _inverse_perm_pre_putaway_manage(self):
        for user in self:
            user._set_pre_putaway_group('warehouse_pre_putaway.group_pre_putaway_manage', user.perm_pre_putaway_manage)

    def _inverse_perm_pre_putaway_config(self):
        for user in self:
            user._set_pre_putaway_group('warehouse_pre_putaway.group_pre_putaway_config', user.perm_pre_putaway_config)
