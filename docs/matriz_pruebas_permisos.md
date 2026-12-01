# Matriz de pruebas de permisos — BioGestor backend

Generada el 01/12/2026 15:22 con `python manage.py permission_test_matrix`.

El comando entra al sistema con cada rol usando tokens JWT reales, llama a los endpoints de datasets y compara la respuesta esperada con la obtenida. Los usuarios y datasets de prueba se crean y se descartan al terminar.

## 1. Matriz de permisos configurada

Permisos guardados en la base de datos. ✅ = permitido · ❌ = denegado.

| Recurso | Operación | Administrador | Product Owner | Ingeniero de Datos | ML Operator | Científico de Datos |
| --- | --- | --- | --- | --- | --- | --- |
| datasets | consultar | ✅ | ✅ | ✅ | ✅ | ✅ |
| datasets | crear | ✅ | ❌ | ✅ | ❌ | ❌ |
| datasets | actualizar | ✅ | ❌ | ✅ | ❌ | ❌ |
| datasets | eliminar | ✅ | ❌ | ❌ | ❌ | ❌ |
| datasets | aprobar | ❌ | ❌ | ❌ | ❌ | ❌ |
| models | consultar | ✅ | ✅ | ✅ | ✅ | ✅ |
| models | crear | ✅ | ❌ | ✅ | ❌ | ❌ |
| models | actualizar | ✅ | ❌ | ✅ | ❌ | ❌ |
| models | eliminar | ✅ | ❌ | ❌ | ❌ | ❌ |
| models | aprobar | ✅ | ✅ | ❌ | ❌ | ❌ |
| experiments | consultar | ✅ | ✅ | ✅ | ✅ | ✅ |
| experiments | crear | ✅ | ✅ | ❌ | ✅ | ❌ |
| experiments | actualizar | ✅ | ❌ | ❌ | ❌ | ❌ |
| experiments | eliminar | ✅ | ❌ | ❌ | ❌ | ❌ |
| experiments | aprobar | ❌ | ❌ | ❌ | ❌ | ❌ |
| users | consultar | ✅ | ❌ | ❌ | ❌ | ❌ |
| users | crear | ✅ | ❌ | ❌ | ❌ | ❌ |
| users | actualizar | ✅ | ❌ | ❌ | ❌ | ❌ |
| users | eliminar | ✅ | ❌ | ❌ | ❌ | ❌ |
| users | aprobar | ❌ | ❌ | ❌ | ❌ | ❌ |
| roles | consultar | ✅ | ❌ | ❌ | ❌ | ❌ |
| roles | crear | ✅ | ❌ | ❌ | ❌ | ❌ |
| roles | actualizar | ✅ | ❌ | ❌ | ❌ | ❌ |
| roles | eliminar | ✅ | ❌ | ❌ | ❌ | ❌ |
| roles | aprobar | ❌ | ❌ | ❌ | ❌ | ❌ |
| audit | consultar | ✅ | ✅ | ✅ | ❌ | ❌ |
| audit | crear | ❌ | ❌ | ❌ | ❌ | ❌ |
| audit | actualizar | ❌ | ❌ | ❌ | ❌ | ❌ |
| audit | eliminar | ❌ | ❌ | ❌ | ❌ | ❌ |
| audit | aprobar | ❌ | ❌ | ❌ | ❌ | ❌ |

## 2. Pruebas de acceso permitido y denegado

Rutas bajo `/api/v1`.

| ID | Caso | Rol | Petición | Esperado | Obtenido | Resultado |
| --- | --- | --- | --- | --- | --- | --- |
| AU-01 | Consultar sin token | — | `GET /datasets/` | 401 | 401 | ✅ Pasó |
| AU-02 | Ver detalle sin token | — | `GET /datasets/<id>/` | 401 | 401 | ✅ Pasó |
| AU-03 | Crear sin token | — | `POST /datasets/` | 401 | 401 | ✅ Pasó |
| AU-04 | Consultar con token inválido | — | `GET /datasets/` | 401 | 401 | ✅ Pasó |
| AU-05 | Usuario inactivo con token | Administrador | `GET /datasets/` | 401 | 401 | ✅ Pasó |
| RO-01 | Consultar datasets | Administrador | `GET /datasets/` | 200 | 200 | ✅ Pasó |
| RO-02 | Ver detalle | Administrador | `GET /datasets/<id>/` | 200 | 200 | ✅ Pasó |
| RO-03 | Crear dataset | Administrador | `POST /datasets/` | 201 | 201 | ✅ Pasó |
| RO-04 | Consultar datasets | Product Owner | `GET /datasets/` | 200 | 200 | ✅ Pasó |
| RO-05 | Ver detalle | Product Owner | `GET /datasets/<id>/` | 200 | 200 | ✅ Pasó |
| RO-06 | Crear dataset | Product Owner | `POST /datasets/` | 403 | 403 | ✅ Pasó |
| RO-07 | Consultar datasets | Ingeniero de Datos | `GET /datasets/` | 200 | 200 | ✅ Pasó |
| RO-08 | Ver detalle | Ingeniero de Datos | `GET /datasets/<id>/` | 200 | 200 | ✅ Pasó |
| RO-09 | Crear dataset | Ingeniero de Datos | `POST /datasets/` | 201 | 201 | ✅ Pasó |
| RO-10 | Consultar datasets | ML Operator | `GET /datasets/` | 200 | 200 | ✅ Pasó |
| RO-11 | Ver detalle | ML Operator | `GET /datasets/<id>/` | 200 | 200 | ✅ Pasó |
| RO-12 | Crear dataset | ML Operator | `POST /datasets/` | 403 | 403 | ✅ Pasó |
| RO-13 | Consultar datasets | Científico de Datos | `GET /datasets/` | 200 | 200 | ✅ Pasó |
| RO-14 | Ver detalle | Científico de Datos | `GET /datasets/<id>/` | 200 | 200 | ✅ Pasó |
| RO-15 | Crear dataset | Científico de Datos | `POST /datasets/` | 403 | 403 | ✅ Pasó |
| RO-16 | Consultar con rol desactivado | Ingeniero de Datos | `GET /datasets/` | 403 | 403 | ✅ Pasó |

## 3. Resumen

| Total | Pasaron | Fallaron |
| --- | --- | --- |
| 21 | 21 | 0 |
