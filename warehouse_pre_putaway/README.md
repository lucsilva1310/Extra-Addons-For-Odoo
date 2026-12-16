# Pre Ubicación de Paletas y Conciliación Inteligente (`warehouse_pre_putaway`)

Módulo para **Odoo 17** diseñado para agilizar la descarga y almacenamiento en rack de mercancía entrante antes de que la recepción administrativa sea validada. Permite a los operarios de almacén escanear y ubicar paletas en racks mediante una pantalla PDA con retroalimentación sonora, alertando discrepancias y conciliando automáticamente los movimientos de inventario al validar la recepción.

---

## ✨ Características Principales

### 1. Pantalla PDA Móvil con Lectura Láser y Alerta Sonora
* **Flujo guiado en 3 pasos:**
  1. Escaneo o búsqueda de **Recepción / Orden de Compra** (con resumen en vivo de paletas ya registradas en rack para ese documento y campo opcional de *N° Factura / Guía*).
  2. Escaneo de **Ubicación (Hueco vacío)** con consulta rápida en modal de **Huecos Vacíos** disponibles.
  3. Escaneo de **Productos** (con soporte opcional para **Lote**) y cantidades.
* **Soporte para Productos Nuevos sin catalogar:** Si llega mercancía física cuyo código de barras aún no existe en Odoo, el operario puede activar el interruptor **Prod. nuevo**, escanear su código y escribir un nombre provisional. Posteriormente, cuando Facturación/Supervisión asigne el `product_id` real en la paleta, el módulo asigna automáticamente ese código de barras al producto si aún no tenía uno.
* **Retroalimentación sonora (`pda_sound.js`):** Utiliza Web Audio API para emitir tonos diferenciados de confirmación exitosa o alerta de error/advertencia en tiempo real al escanear en la PDA.

### 2. Control de Capacidad y Huecos en Rack
* Configura ubicaciones internas como **Apta para paletas** (`allow_pallet_putaway`) y define su **Capacidad (paletas)** (`pallet_capacity`, donde `1` = hueco individual y `0` = sin límite).
* Calcula en tiempo real la ocupación combinando tanto las paletas en estado *En Rack / Parcial* como el stock físico oficial (`stock.quant`), bloqueando el escaneo de huecos llenos y ofreciendo una vista dedicada de **Huecos Vacíos**.

### 3. Conciliación Automática, Backorders y Recepciones en 2 Pasos
* **Disparo al validar recepción:** Al validar una recepción cuyo tipo de operación tiene activo **Conciliar pre ubicación al validar**, el sistema genera y valida automáticamente un traslado interno desde la ubicación de Entrada hacia cada rack pre-ubicado, respetando lotes, paquetes y propietarios.
* **Compatible con Código de Barras y Backorders:** Detecta líneas pistoleadas (`picked=True` en Odoo 17) y hereda automáticamente paletas pendientes a través de la cadena de entregas parciales (`backorder_id`).
* **Ajuste en recepciones de 2 pasos:** Si está activo **Ajustar traslado en 2 pasos**, descuenta o cancela automáticamente el traslado interno encadenado genérico por las unidades que ya fueron enviadas directamente a rack.

### 4. Prevención de Errores y Recuperación Operativa
* **Alerta preventiva de discrepancias:** Antes de validar una recepción, compara las cantidades físicas registradas en rack contra las cantidades a validar en la recepción. Si existen diferencias o productos nuevos sin asignar, despliega un asistente comparativo (*En Rack vs. En Recepción*) pidiendo confirmación explícita.
* **Recuperación de paletas huérfanas en 1 clic:** Si una Orden de Compra o Recepción fue cancelada pero las paletas siguen físicamente en el rack esperando un nuevo documento del mismo proveedor, muestra un banner de aviso en la nueva recepción con el botón **Vincular a esta recepción**.
* **Reversión inteligente en devoluciones:** Al crear o validar una devolución a proveedor (`outgoing` originada de una recepción conciliada), devuelve automáticamente el stock necesario desde el rack hacia Entrada (priorizando los lotes devueltos) y actualiza el estado de la paleta.
* **Gestión manual en ficha de paleta (`stock.pre.putaway`):** Incluye botones para *Conciliar* manualmente, *Cerrar Saldo* (en paletas parciales), *Revertir Conciliación* o *Cancelar*.

### 5. Permisología Granular en Ficha de Usuario
Desde *Ajustes → Usuarios* (pestaña *Permisos de acceso*, sección **Pre Ubicación**), los Administradores de Inventario pueden asignar 3 niveles de acceso:
1. **PDA: Registrar paletas** (`group_pre_putaway_pda`)
2. **Gestionar paletas y conciliar** (`group_pre_putaway_manage`)
3. **Configurar ubicaciones y recepciones** (`group_pre_putaway_config`)

---

## 🛠️ Configuración Inicial

1. **Tipos de Operación (*Inventario → Configuración → Tipos de operaciones*):**
   * Abre el tipo de operación **Recepciones** (`incoming`) y activa **Conciliar pre ubicación al validar**.
   * Opcionalmente activa **Alertar discrepancias antes de validar** y **Ajustar traslado en 2 pasos**.
2. **Ubicaciones de Rack (*Inventario → Configuración → Ubicaciones*):**
   * Activa **Apta para paletas** en los huecos de rack correspondientes (puedes usar edición múltiple en la vista lista) y define su **Capacidad (paletas)**.
3. **Permisos de Usuarios:**
   * Asigna los interruptores de **Pre Ubicación** a los operadores de PDA, personal de facturación/supervisión y administradores.

---

## 📋 Especificaciones Técnicas

* **Nombre técnico:** `warehouse_pre_putaway`
* **Versión:** `17.0.1.3.0`
* **Dependencias:** `stock`, `mail`
* **Modelos nuevos:**
  * `stock.pre.putaway` y `stock.pre.putaway.line` (Registro y trazabilidad de paletas `PAL-YYYY-XXXX`)
  * `stock.pre.putaway.pda` y `stock.pre.putaway.pda.line` (Interfaz operativa PDA)
  * `stock.pre.putaway.confirm.wizard` y `stock.pre.putaway.confirm.wizard.line` (Modal de discrepancias)
* **Licencia:** LGPL-3