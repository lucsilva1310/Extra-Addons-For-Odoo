# Reubicar Sububicaciones y Control de Cestas (`warehouse_location_mover`)

Módulo operativo para **Odoo 17** diseñado para almacenes que trabajan con **cestas, gavetas o sububicaciones móviles** dentro de racks. Permite reubicar contenedores físicos entre racks autorizados desde una interfaz móvil/PDA sin alterar los *quants* de inventario, manteniendo trazabilidad exacta de dónde estuvo cada producto en el momento de cada transacción.

---

## ✨ Características Principales

### 1. App Operativa Mobile-First (PDA y Escritorio)
* **Cambio instantáneo de rack padre:** Actualiza la ubicación padre (`location_id`) de una cesta móvil (`allow_parent_move`) hacia un rack destino válido (`can_hold_movable_locations`) sin crear traslados internos redundantes.
* **Vista previa en vivo:** Muestra la cantidad total de unidades contenidas dentro de la cesta (o etiqueta *Vacía*) y el flujo `Rack Origen → Rack Destino` antes de confirmar.
* **Validaciones de seguridad en backend:**
  * Impide mover cestas que tengan mercancía reservada para despachos/pickings en curso (`assigned` o `partially_available`).
  * Valida pertenencia a la misma compañía y al mismo almacén.
  * Exige que la cesta esté completamente vacía si se intenta mover hacia una **Zona exclusiva de almacenaje de cestas** (ej. `DEPOT`).
* **Historial de sesión y auditoría permanente:** Registra cada reubicación en el modelo `warehouse.location.move.history` (fecha/hora, usuario, cesta, rack origen, rack destino y unidades al momento de mover), con vistas de lista y tabla dinámica (Pivot).

### 2. Congelación de Rutas Históricas (`stock.move.line`)
* Cuando una cesta cambia de rack, Odoo actualiza dinámicamente su `complete_name`. Para evitar pérdida de trazabilidad histórica, este módulo añade los campos **`Ruta Origen (Al momento)`** (`historical_origin_path`) y **`Ruta Destino (Al momento)`** (`historical_dest_path`) en las líneas de movimiento de stock.
* Al instalar o actualizar el módulo, ejecuta automáticamente un proceso de reconstrucción (`_backfill_historical_paths`) que calcula la ruta exacta que tenían las cestas en movimientos pasados cruzando las fechas con el historial de movimientos de racks.

### 3. Reglas de Control y Bloqueo de Mercancía
* **Bloquear entrada en traslados internos (`restrict_internal_incoming`):** Impide validar traslados internos hacia ubicaciones padre estructurales sin existencia física, permitiendo únicamente extraer mercancía o recibir compras externas.
* **Zona exclusiva de almacenaje de cestas (`is_basket_storage_zone`):** Bloquea cualquier ingreso de mercancía tanto en la ubicación configurada (ej. `DEPOT`) como en cualquiera de sus ubicaciones hijas.
* **Restricción a nivel de producto (`restrict_movable_locations`):** Permite marcar productos específicos en `product.template` para prohibir que sean ingresados o trasladados dentro de cestas móviles.
* **Configuración Masiva (`stock.location.bulk.config`):** Asistente accesible desde el menú *Acción* en la vista de lista de ubicaciones para activar o desactivar reglas en lote.

### 4. Permisología Granular y Protección de Ubicaciones
* **Bloqueo global de enlaces `no_open`:** Inyecta dinámicamente `{'no_open': True}` en todos los campos relacionales hacia `stock.location` en vistas `form`, `tree` y `kanban` para evitar que usuarios no autorizados abran o modifiquen fichas de ubicación.
* **Interruptores directos en ficha de usuario (`res.users`):** Permite a los Administradores de Inventario activar o revocar 4 permisos independientes sin necesidad de activar el Modo Desarrollador:
  1. *Mover cestas entre racks (App Mover Ubicaciones)*
  2. *Ver historial permanente de movimientos de cestas*
  3. *Configurar reglas de cestas, bloqueos de traslado y productos*
  4. *Acceder y editar fichas de ubicación (Solo Administradores)*

---

## 🛠️ Configuración Inicial

1. **Asignar permisos:** Ve a *Ajustes → Usuarios y Compañías → Usuarios*, abre la pestaña **Permisos de acceso** y configura los interruptores bajo la sección **Mover Ubicaciones y Control de Cestas** (los Administradores de Inventario actuales reciben los 4 permisos automáticamente al instalar).
2. **Configurar ubicaciones:**
   * Ve a *Inventario → Configuración → Ubicaciones*.
   * Selecciona las cestas y activa **Permitir cambio de ubicación padre (Cesta móvil)** (puedes usar *Acción → Configurar Cestas y Restricciones* para hacerlo masivamente).
   * Selecciona los racks o niveles receptores y activa **Puede alojar cestas / ubicaciones móviles**.
   * Opcionalmente, configura ubicaciones padre con **Bloquear entrada en traslados internos** y zonas de acopio con **Zona exclusiva de almacenaje de cestas (Sin mercancía)**.

---

## 📋 Especificaciones Técnicas

* **Nombre técnico:** `warehouse_location_mover`
* **Dependencias:** `stock`
* **Modelos nuevos:**
  * `warehouse.location.move.history` (Auditoría de movimientos de racks)
  * `warehouse.location.mover` (Wizard operativo PDA)
  * `stock.location.bulk.config` (Wizard de configuración masiva)
* **Licencia:** LGPL-3