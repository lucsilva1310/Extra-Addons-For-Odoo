{
    'name': 'Reubicar Sububicaciones y Control de Cestas',
    'version': '1.2',
    'category': 'Inventory/Inventory',
    'summary': 'App operativa para reubicar cestas, permisología granular y bloqueo de traslados hacia ubicaciones restringidas',
    'description': """
        - App operativa móvil/PDA para mover cestas entre racks autorizados.
        - Permisos granulares visibles en la ficha de cada usuario bajo Inventario.
        - Bloqueo de entrada en traslados internos para ubicaciones padre sin existencia física.
        - Zonas exclusivas de almacenaje de cestas (bloquea mercancía en padre e hijas).
        - Restricción por producto para impedir ubicarlos en cestas móviles.
        - Bloqueo global de enlaces hacia fichas de ubicación para usuarios no administradores.
    """,
    'depends': ['stock'],
    'data': [
        'security/location_mover_security.xml',
        'security/ir.model.access.csv',
        'views/location_mover_views.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
