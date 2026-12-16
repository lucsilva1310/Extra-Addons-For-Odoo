# Extra Addons for Odoo 17 — Gestión Avanzada de Almacén (WMS)

Colección de módulos personalizados para **Odoo 17** orientados a optimizar las operaciones físicas de almacén, control de ubicaciones dinámicas (cestas/contenedores), trazabilidad histórica y flujos de pre-ubicación en recepción mediante terminales PDA/móviles.

---

## 📦 Módulos Incluidos

| Módulo | Nombre Funcional | Versión | Descripción Breve |
| :--- | :--- | :---: | :--- |
| **[`warehouse_location_mover`](./warehouse_location_mover/README.md)** | Reubicar Sububicaciones y Control de Cestas | `1.2` | App operativa PDA para cambiar el rack padre de cestas móviles sin generar movimientos de inventario innecesarios, con auditoría de historial, congelación de rutas históricas y reglas estrictas de bloqueo. |
| **[`warehouse_pre_putaway`](./warehouse_pre_putaway/README.md)** | Pre Ubicación | `17.0.1.3.0` | Gestión de pre-recepción de paletas en racks mediante PDA con alerta sonora, control de capacidad por hueco, detección de discrepancias antes de validar recepciones y conciliación/reversión automática. |

---

## ⚙️ Requisitos Generales

* **Odoo:** Versión `17.0` (Community o Enterprise).
* **Dependencias nativas:** `stock` (Inventario), `mail` (Conversaciones/Chatter).
* **Python:** Dependencia opcional `Pillow` (`PIL`) utilizada por `warehouse_pre_putaway` en su `post_init_hook` para normalizar el icono de la aplicación.

---

## 🚀 Instalación

1. Clona este repositorio dentro de tu carpeta de `extra-addons` de Odoo:
   ```bash
   git clone https://github.com/lucsilva1310/Extra-Addons-For-Odoo.git
   ```
2. Asegúrate de que la ruta esté incluida en el parámetro `addons_path` de tu archivo `odoo.conf`.
3. Reinicia el servicio de Odoo.
4. Activa el **Modo Desarrollador** (opcional), ve al menú **Aplicaciones**, haz clic en **Actualizar lista de aplicaciones**, busca cada módulo por su nombre técnico e instálalo.

---

## 🔗 Compatibilidad entre Módulos

Ambos módulos funcionan de manera independiente, pero están diseñados para convivir e integrarse de forma nativa en el mismo almacén:
* Si ambos están instalados, `warehouse_pre_putaway` respeta automáticamente las zonas exclusivas de almacenaje de cestas vacías (`is_basket_storage_zone`) y los bloqueos de entrada en traslados internos (`restrict_internal_incoming`) definidos en `warehouse_location_mover`, impidiendo ubicar paletas de mercancía en zonas reservadas para cestas vacías.

---

## 📄 Licencia

Todos los módulos de este repositorio se distribuyen bajo la licencia **LGPL-3** (`LGPL-3.0`).