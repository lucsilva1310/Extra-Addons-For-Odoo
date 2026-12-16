import ast
from markupsafe import Markup
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class BaseModelLocationNoOpen(models.AbstractModel):
    _inherit = 'base'

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id=view_id, view_type=view_type, **options)
        if view_type in ('form', 'tree', 'kanban') and not self.env.su:
            can_open_location = (
                self.env.user.has_group('stock.group_stock_manager')
                and self.env.user.has_group('warehouse_location_mover.group_location_access')
            )
            if not can_open_location:
                location_fields = {
                    fname for fname, field in self._fields.items()
                    if getattr(field, 'comodel_name', None) == 'stock.location'
                }
                if location_fields:
                    for node in arch.xpath('//field'):
                        fname = node.get('name')
                        if fname in location_fields:
                            raw_opts = node.get('options')
                            try:
                                opts = ast.literal_eval(raw_opts) if raw_opts else {}
                                if not isinstance(opts, dict):
                                    opts = {}
                            except Exception:
                                opts = {}
                            opts['no_open'] = True
                            node.set('options', repr(opts))
        return arch, view


class StockLocation(models.Model):
    _inherit = 'stock.location'

    allow_parent_move = fields.Boolean(
        string='Permitir cambio de ubicación padre (Cesta móvil)',
        default=False,
        copy=False,
        help='Si está activo, esta cesta podrá cambiarse de rack desde la app Mover Ubicaciones.',
    )
    can_hold_movable_locations = fields.Boolean(
        string='Puede alojar cestas / ubicaciones móviles',
        default=False,
        copy=False,
        help='Si está activo, este rack o nivel aparecerá como destino válido para recibir cestas.',
    )
    restrict_internal_incoming = fields.Boolean(
        string='Bloquear entrada en traslados internos',
        default=False,
        copy=False,
        help='Impide validar traslados internos hacia esta ubicación (útil para ubicaciones padre sin existencia física). Sí permite sacar mercancía de ella y recepciones externas.',
    )
    is_basket_storage_zone = fields.Boolean(
        string='Zona exclusiva de almacenaje de cestas (Sin mercancía)',
        default=False,
        copy=False,
        help='Si está activo (ej. DEPOT), no se permitirá ingresar mercancía ni en esta ubicación ni en ninguna de sus ubicaciones hijas.',
    )
    basket_move_count = fields.Integer(
        string='Movimientos de Rack',
        compute='_compute_basket_move_count',
    )

    def _compute_basket_move_count(self):
        History = self.env['warehouse.location.move.history'].sudo()
        for loc in self:
            if loc.allow_parent_move:
                loc.basket_move_count = History.search_count([('location_id', '=', loc.id)])
            else:
                loc.basket_move_count = 0

    def action_view_basket_move_history(self):
        self.ensure_one()
        return {
            'name': _('Historial de Racks: %s') % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'warehouse.location.move.history',
            'view_mode': 'tree,pivot',
            'domain': [('location_id', '=', self.id)],
            'context': {'default_location_id': self.id},
        }

    @api.model
    def _init_location_access_group(self):
        group_ids = [
            self.env.ref('warehouse_location_mover.group_location_mover_user', raise_if_not_found=False),
            self.env.ref('warehouse_location_mover.group_location_mover_history', raise_if_not_found=False),
            self.env.ref('warehouse_location_mover.group_location_mover_config', raise_if_not_found=False),
            self.env.ref('warehouse_location_mover.group_location_access', raise_if_not_found=False),
        ]
        group_manager = self.env.ref('stock.group_stock_manager', raise_if_not_found=False)
        if group_manager and group_manager.users:
            user_cmds = [(4, u.id) for u in group_manager.users]
            for grp in filter(None, group_ids):
                grp.sudo().write({'users': user_cmds})

    def _check_location_access_permission(self):
        if not self.env.su:
            can_access = (
                self.env.user.has_group('stock.group_stock_manager')
                and self.env.user.has_group('warehouse_location_mover.group_location_access')
            )
            if not can_access:
                raise AccessError(_(
                    'Solo un Administrador de Inventario con el permiso habilitado puede abrir o editar fichas de ubicación.'
                ))

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        if view_type == 'form':
            self._check_location_access_permission()
        return super()._get_view(view_id=view_id, view_type=view_type, **options)

    @api.model_create_multi
    def create(self, vals_list):
        self._check_location_access_permission()
        return super().create(vals_list)

    def write(self, vals):
        config_fields = {
            'allow_parent_move',
            'can_hold_movable_locations',
            'restrict_internal_incoming',
            'is_basket_storage_zone',
        }
        remaining = set(vals.keys()) - {'last_inventory_date'}
        if remaining:
            if remaining.issubset(config_fields) and self.env.user.has_group('warehouse_location_mover.group_location_mover_config'):
                pass
            else:
                self._check_location_access_permission()
        return super().write(vals)

    def unlink(self):
        self._check_location_access_permission()
        return super().unlink()


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    restrict_movable_locations = fields.Boolean(
        string='Restringir ubicación en cestas (ubicaciones móviles)',
        default=False,
        copy=True,
        help='Si está activo, este producto no podrá ser ubicado ni trasladado dentro de cestas móviles.',
    )


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    historical_origin_path = fields.Char(
        string='Ruta Origen (Al momento)',
        readonly=True,
        index=True,
        help='Ruta completa exacta que tenía la ubicación origen en el instante en que se movió el producto.',
    )
    historical_dest_path = fields.Char(
        string='Ruta Destino (Al momento)',
        readonly=True,
        index=True,
        help='Ruta completa exacta que tenía la ubicación destino en el instante en que se movió el producto.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for ml in records:
            if ml.state == 'done':
                ml.sudo().write({
                    'historical_origin_path': ml.location_id.complete_name or False,
                    'historical_dest_path': ml.location_dest_id.complete_name or False,
                })
        return records

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') == 'done':
            for ml in self.sudo():
                update_vals = {}
                if not ml.historical_origin_path and ml.location_id:
                    update_vals['historical_origin_path'] = ml.location_id.complete_name
                if not ml.historical_dest_path and ml.location_dest_id:
                    update_vals['historical_dest_path'] = ml.location_dest_id.complete_name
                if update_vals:
                    ml.write(update_vals)
        return res

    @api.model
    def _resolve_path_at_timestamp(self, location, move_dt, history_by_loc):
        if not location:
            return False
        if not location.allow_parent_move or not move_dt:
            return location.complete_name
        # Busca el primer cambio de rack ocurrido DESPUÉS del movimiento del producto
        for hist in history_by_loc.get(location.id, ()):
            if hist.move_date > move_dt:
                if hist.old_parent_id:
                    return f"{hist.old_parent_id.complete_name}/{location.name}"
                return location.name
        return location.complete_name

    @api.model
    def _backfill_historical_paths(self):
        History = self.env['warehouse.location.move.history'].sudo()
        all_hist = History.search([], order='move_date asc, id asc')
        history_by_loc = {}
        for h in all_hist:
            history_by_loc.setdefault(h.location_id.id, []).append(h)

        done_lines = self.sudo().search([
            ('state', '=', 'done'),
            '|',
            ('historical_origin_path', '=', False),
            ('historical_dest_path', '=', False),
        ], limit=5000)

        for ml in done_lines:
            vals = {}
            if not ml.historical_origin_path and ml.location_id:
                vals['historical_origin_path'] = self._resolve_path_at_timestamp(
                    ml.location_id, ml.date, history_by_loc
                )
            if not ml.historical_dest_path and ml.location_dest_id:
                vals['historical_dest_path'] = self._resolve_path_at_timestamp(
                    ml.location_dest_id, ml.date, history_by_loc
                )
            if vals:
                ml.write(vals)


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def button_validate(self):
        self._check_location_and_product_restrictions()
        return super().button_validate()

    def _check_location_and_product_restrictions(self):
        Location = self.env['stock.location'].sudo()
        for picking in self:
            is_internal = picking.picking_type_code == 'internal'
            lines_to_check = picking.move_line_ids or picking.move_ids
            has_any_done = False
            if picking.move_line_ids:
                sample = picking.move_line_ids[0]
                qty_attr = 'quantity' if 'quantity' in sample._fields else 'qty_done'
                has_any_done = any(getattr(l, qty_attr, 0.0) > 0 for l in picking.move_line_ids)

            for line in lines_to_check:
                dest_loc = line.location_dest_id
                if not dest_loc:
                    continue

                if line._name == 'stock.move.line':
                    qty_attr = 'quantity' if 'quantity' in line._fields else 'qty_done'
                    qty_val = getattr(line, qty_attr, 0.0)
                    if has_any_done and qty_val <= 0:
                        continue

                self._validate_destination_rules(
                    product=line.product_id,
                    dest_loc=dest_loc,
                    is_internal=is_internal,
                    Location=Location,
                )

    @api.model
    def _validate_destination_rules(self, product, dest_loc, is_internal, Location=None):
        if Location is None:
            Location = self.env['stock.location'].sudo()

        # 1. Bloquear entrada solo en traslados internos hacia ubicaciones restringidas
        if is_internal and dest_loc.restrict_internal_incoming:
            raise ValidationError(_(
                'Traslado bloqueado: La ubicación "%s" está configurada para NO recibir mercancía mediante traslados internos '
                '(solo se permite retirar mercancía de ella).'
            ) % dest_loc.display_name)

        ancestor_ids = [int(x) for x in (dest_loc.parent_path or '').split('/') if x]
        if not ancestor_ids:
            ancestor_ids = [dest_loc.id]

        # 2. Zona exclusiva de almacenaje de cestas (ej. DEPOT): bloquea mercancía en padre e hijas
        depot_zone = Location.search([
            ('id', 'in', ancestor_ids),
            ('is_basket_storage_zone', '=', True),
        ], limit=1)
        if depot_zone:
            if depot_zone.id == dest_loc.id:
                raise ValidationError(_(
                    'Operación bloqueada: "%s" es una zona exclusiva para almacenar cestas vacías y no admite mercancía.'
                ) % depot_zone.display_name)
            raise ValidationError(_(
                'Operación bloqueada: La ubicación "%s" está dentro de "%s" (zona exclusiva para cestas vacías) '
                'y no puede recibir mercancía.'
            ) % (dest_loc.display_name, depot_zone.display_name))

        # 3. Producto con prohibición de ubicarse en cestas móviles
        if product and product.restrict_movable_locations:
            movable_basket = Location.search([
                ('id', 'in', ancestor_ids),
                ('allow_parent_move', '=', True),
            ], limit=1)
            if movable_basket:
                raise ValidationError(_(
                    'Operación bloqueada: El producto "%s" tiene restringido ubicarse en cestas o ubicaciones móviles ("%s").'
                ) % (product.display_name, movable_basket.display_name))


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _action_done(self, cancel_backorder=False):
        Picking = self.env['stock.picking']
        Location = self.env['stock.location'].sudo()
        for move in self:
            is_internal = (
                move.picking_id.picking_type_code == 'internal'
                if move.picking_id
                else (move.location_id.usage == 'internal' and move.location_dest_id.usage == 'internal')
            )
            if move.move_line_ids:
                for ml in move.move_line_ids:
                    qty_attr = 'quantity' if 'quantity' in ml._fields else 'qty_done'
                    if getattr(ml, qty_attr, 0.0) > 0 and ml.location_dest_id:
                        Picking._validate_destination_rules(
                            product=ml.product_id or move.product_id,
                            dest_loc=ml.location_dest_id,
                            is_internal=is_internal,
                            Location=Location,
                        )
            elif move.location_dest_id:
                Picking._validate_destination_rules(
                    product=move.product_id,
                    dest_loc=move.location_dest_id,
                    is_internal=is_internal,
                    Location=Location,
                )

        res = super()._action_done(cancel_backorder=cancel_backorder)

        # Congelar la ruta exacta de origen y destino en cada línea de movimiento ejecutada
        for ml in self.mapped('move_line_ids').sudo():
            if ml.state == 'done':
                ml.write({
                    'historical_origin_path': ml.location_id.complete_name or False,
                    'historical_dest_path': ml.location_dest_id.complete_name or False,
                })
        return res


class StockLocationBulkConfig(models.TransientModel):
    _name = 'stock.location.bulk.config'
    _description = 'Configuración Masiva de Ubicaciones y Cestas'

    location_ids = fields.Many2many(
        'stock.location',
        string='Ubicaciones seleccionadas',
        readonly=True,
    )
    location_count = fields.Integer(
        string='Ubicaciones seleccionadas',
        compute='_compute_location_count',
    )
    set_allow_parent_move = fields.Selection(
        selection=[
            ('keep', 'No modificar'),
            ('enable', 'Activar (Permitir mover como cesta)'),
            ('disable', 'Desactivar'),
        ],
        string='Permitir cambio de ubicación padre (Cesta)',
        default='keep',
        required=True,
    )
    set_can_hold_movable = fields.Selection(
        selection=[
            ('keep', 'No modificar'),
            ('enable', 'Activar (Puede alojar cestas)'),
            ('disable', 'Desactivar'),
        ],
        string='Puede alojar cestas / ubicaciones móviles',
        default='keep',
        required=True,
    )
    set_restrict_internal_incoming = fields.Selection(
        selection=[
            ('keep', 'No modificar'),
            ('enable', 'Activar (Bloquear entrada en traslados internos)'),
            ('disable', 'Desactivar'),
        ],
        string='Bloquear entrada en traslados internos',
        default='keep',
        required=True,
    )
    set_is_basket_storage_zone = fields.Selection(
        selection=[
            ('keep', 'No modificar'),
            ('enable', 'Activar (Zona exclusiva cestas vacías)'),
            ('disable', 'Desactivar'),
        ],
        string='Zona exclusiva de almacenaje de cestas (Sin mercancía)',
        default='keep',
        required=True,
    )

    @api.depends('location_ids')
    def _compute_location_count(self):
        for rec in self:
            rec.location_count = len(rec.location_ids)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        active_ids = self.env.context.get('active_ids', [])
        if active_ids and 'location_ids' in fields_list:
            res['location_ids'] = [(6, 0, active_ids)]
        return res

    def action_apply_bulk_config(self):
        self.ensure_one()
        if not self.env.user.has_group('warehouse_location_mover.group_location_mover_config'):
            raise AccessError(_('No tienes permisos para configurar reglas de ubicaciones y cestas.'))

        if not self.location_ids:
            raise UserError(_('No hay ubicaciones seleccionadas.'))

        vals = {}
        mapping = {
            'allow_parent_move': self.set_allow_parent_move,
            'can_hold_movable_locations': self.set_can_hold_movable,
            'restrict_internal_incoming': self.set_restrict_internal_incoming,
            'is_basket_storage_zone': self.set_is_basket_storage_zone,
        }
        for field_name, choice in mapping.items():
            if choice == 'enable':
                vals[field_name] = True
            elif choice == 'disable':
                vals[field_name] = False

        if not vals:
            raise UserError(_('Selecciona "Activar" o "Desactivar" en al menos una opción.'))

        self.location_ids.sudo().write(vals)

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Configuración Aplicada'),
                'message': _('Se actualizaron %s ubicación(es) correctamente.') % len(self.location_ids),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }


class WarehouseLocationMoveHistory(models.Model):
    _name = 'warehouse.location.move.history'
    _description = 'Historial de Movimientos de Cestas'
    _order = 'move_date desc, id desc'
    _rec_name = 'location_id'

    move_date = fields.Datetime(
        string='Fecha y Hora',
        default=fields.Datetime.now,
        required=True,
        readonly=True,
        index=True,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Usuario',
        default=lambda self: self.env.user,
        required=True,
        readonly=True,
        index=True,
    )
    location_id = fields.Many2one(
        'stock.location',
        string='Cesta Movida',
        required=True,
        readonly=True,
        ondelete='restrict',
        index=True,
    )
    old_parent_id = fields.Many2one(
        'stock.location',
        string='Rack Origen',
        readonly=True,
        ondelete='set null',
    )
    new_parent_id = fields.Many2one(
        'stock.location',
        string='Rack Destino',
        required=True,
        readonly=True,
        ondelete='restrict',
        index=True,
    )
    stock_qty = fields.Float(
        string='Unidades al Mover',
        readonly=True,
        digits='Product Unit of Measure',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Compañía',
        readonly=True,
    )


class WarehouseLocationMover(models.TransientModel):
    _name = 'warehouse.location.mover'
    _description = 'Mover Cestas de Rack'
    _rec_name = 'display_title'

    display_title = fields.Char(default='Mover Cesta', readonly=True)

    location_id = fields.Many2one(
        'stock.location',
        string='Cesta a mover',
        domain="[('allow_parent_move', '=', True), ('usage', '=', 'internal')]",
    )
    new_parent_id = fields.Many2one(
        'stock.location',
        string='Rack destino',
        domain="[('can_hold_movable_locations', '=', True), ('usage', 'in', ('internal', 'view')), ('id', '!=', location_id)]",
    )
    preview_html = fields.Html(
        string='Resumen',
        compute='_compute_preview_html',
        sanitize=False,
    )
    history_html = fields.Html(
        string='Movimientos recientes',
        readonly=True,
        sanitize=False,
    )

    def _get_location_total_qty(self, location):
        quants = self.env['stock.quant'].sudo().search([
            ('location_id', 'child_of', location.id),
            ('quantity', '>', 0),
        ])
        return sum(quants.mapped('quantity'))

    @api.depends('location_id', 'new_parent_id')
    def _compute_preview_html(self):
        for rec in self:
            if not rec.location_id:
                rec.preview_html = False
                continue

            total_qty = rec._get_location_total_qty(rec.location_id)

            if total_qty > 0:
                stock_badge = Markup(
                    '<span class="badge rounded-pill bg-info text-dark ms-2">%g uds</span>'
                ) % total_qty
            else:
                stock_badge = Markup(
                    '<span class="badge rounded-pill bg-secondary ms-2">Vacía</span>'
                )

            current_parent = rec.location_id.location_id.display_name or _('Sin asignar')

            if rec.new_parent_id:
                rec.preview_html = Markup("""
                    <div class="alert alert-primary border-0 py-2 px-3 my-2">
                        <div class="d-flex align-items-center justify-content-between mb-1">
                            <span class="fw-bold text-dark fs-6">%s</span>
                            %s
                        </div>
                        <div class="d-flex flex-wrap align-items-center gap-1 small">
                            <span class="badge bg-white text-dark border">%s</span>
                            <i class="fa fa-arrow-right text-primary mx-1"></i>
                            <span class="badge bg-success">%s</span>
                        </div>
                    </div>
                """) % (
                    rec.location_id.name,
                    stock_badge,
                    current_parent,
                    rec.new_parent_id.display_name,
                )
            else:
                rec.preview_html = Markup("""
                    <div class="alert alert-light border py-2 px-3 my-2">
                        <div class="d-flex align-items-center justify-content-between">
                            <div>
                                <span class="fw-bold text-dark">%s</span>%s
                            </div>
                            <span class="badge bg-secondary">%s</span>
                        </div>
                    </div>
                """) % (
                    rec.location_id.name,
                    stock_badge,
                    current_parent,
                )

    def action_clear_fields(self):
        self.ensure_one()
        self.write({
            'location_id': False,
            'new_parent_id': False,
        })

    def _append_session_history(self, moved_name, old_parent, new_parent):
        now_local = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        time_str = now_local.strftime('%H:%M')

        new_row = Markup("""
            <tr>
                <td class="text-muted small text-nowrap">%s</td>
                <td class="fw-bold text-dark">%s</td>
                <td class="small text-muted">%s</td>
                <td><span class="badge bg-success">%s</span></td>
            </tr>
        """) % (time_str, moved_name, old_parent, new_parent)

        existing = self.history_html or ''
        marker_start = '<!-- ROWS_START -->'
        marker_end = '<!-- ROWS_END -->'
        if marker_start in existing and marker_end in existing:
            prev_rows = existing.split(marker_start)[1].split(marker_end)[0]
            rows_block = new_row + Markup(prev_rows)
        else:
            rows_block = new_row

        return Markup("""
            <div class="mt-3 pt-2 border-top">
                <div class="small fw-bold text-muted text-uppercase mb-2">
                    <i class="fa fa-history me-1"></i> Últimos movimientos (sesión actual)
                </div>
                <div class="table-responsive">
                    <table class="table table-sm align-middle mb-0">
                        <thead class="table-light small text-muted">
                            <tr>
                                <th>Hora</th>
                                <th>Cesta</th>
                                <th>Origen</th>
                                <th>Destino</th>
                            </tr>
                        </thead>
                        <tbody>
                            <!-- ROWS_START -->%s<!-- ROWS_END -->
                        </tbody>
                    </table>
                </div>
            </div>
        """) % rows_block

    def action_confirm_move(self):
        self.ensure_one()
        if not self.env.user.has_group('warehouse_location_mover.group_location_mover_user'):
            raise AccessError(_('No tienes permiso para mover cestas de rack.'))

        if not self.location_id or not self.new_parent_id:
            raise UserError(_('Selecciona la cesta y el rack destino antes de confirmar.'))

        source = self.location_id
        target = self.new_parent_id

        # 1. Validación estricta en backend
        if not source.allow_parent_move:
            raise ValidationError(_('La cesta "%s" no está habilitada para moverse.') % source.display_name)

        if not target.can_hold_movable_locations:
            raise ValidationError(_('El destino "%s" no está habilitado para recibir cestas.') % target.display_name)

        # 2. Evitar movimientos redundantes o recursivos
        if source.id == target.id:
            raise UserError(_('La cesta y el destino no pueden ser el mismo.'))

        if source.location_id.id == target.id:
            raise UserError(_('La cesta "%s" ya se encuentra en "%s".') % (source.name, target.display_name))

        if target.parent_path and str(source.id) in target.parent_path.split('/'):
            raise UserError(_('No puedes mover una ubicación dentro de sí misma.'))

        # 3. Validar misma compañía y mismo almacén
        if source.company_id != target.company_id:
            raise ValidationError(_('La cesta y el rack destino pertenecen a compañías distintas.'))

        if source.warehouse_id and target.warehouse_id and source.warehouse_id != target.warehouse_id:
            raise ValidationError(_(
                'No se permite mover cestas entre almacenes distintos (%s -> %s).'
            ) % (source.warehouse_id.name, target.warehouse_id.name))

        # 4. Bloquear si hay reservas de picking activas
        reserved_lines = self.env['stock.move.line'].sudo().search_count([
            ('location_id', 'child_of', source.id),
            ('state', 'in', ('assigned', 'partially_available')),
        ])
        if reserved_lines:
            raise UserError(_(
                'No se puede mover "%s" porque tiene mercancía reservada para un despacho en curso.'
            ) % source.display_name)

        current_qty = self._get_location_total_qty(source)

        # 5. Si el destino es una zona exclusiva de almacenaje de cestas (ej. DEPOT), exigir cesta vacía
        target_ancestors = [int(x) for x in (target.parent_path or '').split('/') if x] or [target.id]
        depot_zone = self.env['stock.location'].sudo().search([
            ('id', 'in', target_ancestors),
            ('is_basket_storage_zone', '=', True),
        ], limit=1)
        if depot_zone and current_qty > 0:
            raise UserError(_(
                'No puedes mover "%s" hacia "%s" (zona exclusiva para cestas vacías) porque aún contiene %g unidad(es). '
                'Retira la mercancía primero.'
            ) % (source.display_name, depot_zone.display_name, current_qty))

        old_parent = source.location_id
        old_parent_name = old_parent.display_name or _('Sin asignar')
        moved_name = source.name
        new_parent_name = target.display_name

        # 6. Cambiar rack padre sin tocar stock.quant
        source.sudo().write({'location_id': target.id})

        # 7. Guardar registro permanente en el historial de auditoría
        self.env['warehouse.location.move.history'].sudo().create({
            'move_date': fields.Datetime.now(),
            'user_id': self.env.user.id,
            'location_id': source.id,
            'old_parent_id': old_parent.id if old_parent else False,
            'new_parent_id': target.id,
            'stock_qty': current_qty,
            'company_id': source.company_id.id or self.env.company.id,
        })

        updated_history = self._append_session_history(moved_name, old_parent_name, new_parent_name)

        # 8. Limpiar selectores para el siguiente escaneo
        self.write({
            'location_id': False,
            'new_parent_id': False,
            'history_html': updated_history,
        })

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Cesta Movida'),
                'message': _('"%s" ahora está en %s.') % (moved_name, new_parent_name),
                'type': 'success',
                'sticky': False,
            },
        }


class ResUsers(models.Model):
    _inherit = 'res.users'

    perm_mover_use = fields.Boolean(
        string='Mover cestas entre racks (App Mover Ubicaciones)',
        compute='_compute_mover_permissions',
        inverse='_inverse_perm_mover_use',
    )
    perm_mover_history = fields.Boolean(
        string='Ver historial permanente de movimientos de cestas',
        compute='_compute_mover_permissions',
        inverse='_inverse_perm_mover_history',
    )
    perm_mover_config = fields.Boolean(
        string='Configurar reglas de cestas, bloqueos de traslado y productos',
        compute='_compute_mover_permissions',
        inverse='_inverse_perm_mover_config',
    )
    perm_location_access = fields.Boolean(
        string='Acceder y editar fichas de ubicación (Solo Administradores)',
        compute='_compute_mover_permissions',
        inverse='_inverse_perm_location_access',
    )

    @api.depends('groups_id')
    def _compute_mover_permissions(self):
        g_use = self.env.ref('warehouse_location_mover.group_location_mover_user', raise_if_not_found=False)
        g_hist = self.env.ref('warehouse_location_mover.group_location_mover_history', raise_if_not_found=False)
        g_conf = self.env.ref('warehouse_location_mover.group_location_mover_config', raise_if_not_found=False)
        g_loc = self.env.ref('warehouse_location_mover.group_location_access', raise_if_not_found=False)
        for user in self:
            user_groups = user.groups_id
            user.perm_mover_use = bool(g_use and g_use in user_groups)
            user.perm_mover_history = bool(g_hist and g_hist in user_groups)
            user.perm_mover_config = bool(g_conf and g_conf in user_groups)
            user.perm_location_access = bool(g_loc and g_loc in user_groups)

    def _set_mover_group(self, xmlid, enabled):
        if not self.env.su and not self.env.user.has_group('stock.group_stock_manager'):
            raise AccessError(_('Solo un Administrador de Inventario puede asignar o retirar estos permisos.'))
        group = self.env.ref(xmlid, raise_if_not_found=False)
        if not group:
            return
        cmd = (4, group.id) if enabled else (3, group.id)
        for user in self:
            user.sudo().write({'groups_id': [cmd]})

    def _inverse_perm_mover_use(self):
        for user in self:
            user._set_mover_group('warehouse_location_mover.group_location_mover_user', user.perm_mover_use)

    def _inverse_perm_mover_history(self):
        for user in self:
            user._set_mover_group('warehouse_location_mover.group_location_mover_history', user.perm_mover_history)

    def _inverse_perm_mover_config(self):
        for user in self:
            user._set_mover_group('warehouse_location_mover.group_location_mover_config', user.perm_mover_config)

    def _inverse_perm_location_access(self):
        for user in self:
            user._set_mover_group('warehouse_location_mover.group_location_access', user.perm_location_access)
