{
    'name': 'Pre Ubicación',
    'version': '17.0.1.3.0',
    'category': 'Inventory/Inventory',
    'summary': 'Pre ubicación de paletas en rack, alerta de discrepancias y conciliación inteligente',
    'description': """
        - Pantalla PDA móvil con lectura láser, resumen en vivo de la recepción, consulta de huecos vacíos y alerta sonora.
        - Compatible con pistoleo parcial de la app Código de Barras (Odoo 17) y entregas parciales (Backorders).
        - Alerta preventiva antes de validar recepciones si los productos o cantidades no coinciden con el rack.
        - Recuperación en 1 clic de paletas huérfanas cuando se cancela una recepción/OC y se crea una nueva.
        - Conciliación automática vinculada a recepción/OC y reversión inteligente en devoluciones totales o parciales.
    """,
    'depends': ['stock', 'mail'],
    'data': [
        'security/pre_putaway_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'views/pre_putaway_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'warehouse_pre_putaway/static/src/js/pda_sound.js',
        ],
    },
    'post_init_hook': '_normalize_app_icon',
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
