"""Matriz inicial de permisos de BioGestor.

Esta matriz solo define la configuración INICIAL (basada en la Tabla 2 del
Reporte Ejecutivo). Se carga en la base de datos mediante una migración de
datos o con el comando ``load_permission_matrix``. Después de eso, la fuente
de verdad son las tablas Role y AccessPermission, que el administrador puede
modificar sin cambiar el código.
"""

VIEW = "view"
CREATE = "create"
UPDATE = "update"
DELETE = "delete"
APPROVE = "approve"

ACTIONS = [VIEW, CREATE, UPDATE, DELETE, APPROVE]

RESOURCES = {
    "datasets": "Datasets",
    "models": "Modelos y versiones",
    "experiments": "Experimentos y resultados",
    "users": "Usuarios",
    "roles": "Roles y permisos",
    "audit": "Auditoría",
}

ROLES = {
    "administrator": "Administrador",
    "product_owner": "Product Owner",
    "data_engineer": "Ingeniero de Datos",
    "ml_operator": "ML Operator",
    "data_scientist": "Científico de Datos",
}

INITIAL_MATRIX = {
    "administrator": {
        "datasets": [VIEW, CREATE, UPDATE, DELETE],
        "models": [VIEW, CREATE, UPDATE, DELETE, APPROVE],
        "experiments": [VIEW, CREATE, UPDATE, DELETE],
        "users": [VIEW, CREATE, UPDATE, DELETE],
        "roles": [VIEW, CREATE, UPDATE, DELETE],
        "audit": [VIEW],
    },
    "product_owner": {
        "datasets": [VIEW],
        "models": [VIEW, APPROVE],
        "experiments": [VIEW, CREATE],
        "audit": [VIEW],
    },
    "data_engineer": {
        "datasets": [VIEW, CREATE, UPDATE],
        "models": [VIEW, CREATE, UPDATE],
        "experiments": [VIEW],
        "audit": [VIEW],
    },
    "ml_operator": {
        "datasets": [VIEW],
        "models": [VIEW],
        "experiments": [VIEW, CREATE],
    },
    "data_scientist": {
        "datasets": [VIEW],
        "models": [VIEW],
        "experiments": [VIEW],
    },
}


def apply_initial_matrix(role_model, permission_model):
    """Crea roles y permisos de la matriz inicial.

    Es idempotente: se puede ejecutar varias veces sin duplicar registros.
    Solo AGREGA permisos; no quita los que el administrador haya añadido
    después. Recibe las clases de modelo para poder usarse tanto desde una
    migración (apps.get_model) como desde un comando de gestión.
    """
    permissions = {}
    for resource, resource_label in RESOURCES.items():
        for action in ACTIONS:
            permission, _ = permission_model.objects.get_or_create(
                resource=resource,
                action=action,
                defaults={"description": f"{action} - {resource_label}"},
            )
            permissions[(resource, action)] = permission

    for role_code, role_name in ROLES.items():
        role, _ = role_model.objects.get_or_create(
            code=role_code,
            defaults={"name": role_name},
        )
        allowed = [
            permissions[(resource, action)]
            for resource, actions in INITIAL_MATRIX.get(role_code, {}).items()
            for action in actions
        ]
        role.permissions.add(*allowed)
