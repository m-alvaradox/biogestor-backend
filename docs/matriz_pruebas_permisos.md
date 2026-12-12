# Matriz de pruebas de permisos

Generada el 11/12/2026 14:38 con `python manage.py matriz_permisos`.

Cada fila es una petición real a la API. `—` significa sin token.

| ID | Rol | Petición | Esperado | Obtenido | Resultado |
|---|---|---|---|---|---|
| AU-01 | — | GET /datasets/ | 401 | 401 | PASÓ |
| AU-02 | — | GET /datasets/<id>/ | 401 | 401 | PASÓ |
| AU-03 | — | POST /datasets/ | 401 | 401 | PASÓ |
| AU-04 | — | PUT /datasets/<id>/ | 401 | 401 | PASÓ |
| AU-05 | — | PATCH /datasets/<id>/ | 401 | 401 | PASÓ |
| AU-06 | — | DELETE /datasets/<id>/ | 401 | 401 | PASÓ |
| AU-07 | — | GET /users/ | 401 | 401 | PASÓ |
| AU-08 | — | GET /auth/me/ | 401 | 401 | PASÓ |
| AU-09 | — | GET /datasets/<id>/versions/ | 401 | 401 | PASÓ |
| AU-10 | — | POST /datasets/<id>/versions/ | 401 | 401 | PASÓ |
| AU-11 | Token inválido | GET /datasets/ | 401 | 401 | PASÓ |
| AU-12 | Token vencido | GET /datasets/ | 401 | 401 | PASÓ |
| AU-13 | Usuario inactivo | GET /datasets/ | 401 | 401 | PASÓ |
| RO-01 | Administrador | GET /datasets/ | 200 | 200 | PASÓ |
| RO-02 | Administrador | GET /datasets/<id>/ | 200 | 200 | PASÓ |
| RO-03 | Administrador | POST /datasets/ | 201 | 201 | PASÓ |
| RO-04 | Administrador | PUT /datasets/<id>/ | 200 | 200 | PASÓ |
| RO-05 | Administrador | PATCH /datasets/<id>/ | 200 | 200 | PASÓ |
| RO-06 | Administrador | DELETE /datasets/<id>/ | 204 | 204 | PASÓ |
| RO-07 | Administrador | GET /users/ | 200 | 200 | PASÓ |
| RO-08 | Administrador | GET /auth/me/ | 200 | 200 | PASÓ |
| RO-09 | Administrador | GET /datasets/<id>/versions/ | 200 | 200 | PASÓ |
| RO-10 | Administrador | POST /datasets/<id>/versions/ | 201 | 201 | PASÓ |
| RO-11 | Administrador | GET /datasets/<id>/versions/<vid>/ | 200 | 200 | PASÓ |
| RO-12 | Rol sin permisos | GET /datasets/ | 403 | 403 | PASÓ |
| RO-13 | Rol sin permisos | GET /datasets/<id>/ | 403 | 403 | PASÓ |
| RO-14 | Rol sin permisos | POST /datasets/ | 403 | 403 | PASÓ |
| RO-15 | Rol sin permisos | PUT /datasets/<id>/ | 403 | 403 | PASÓ |
| RO-16 | Rol sin permisos | PATCH /datasets/<id>/ | 403 | 403 | PASÓ |
| RO-17 | Rol sin permisos | DELETE /datasets/<id>/ | 403 | 403 | PASÓ |
| RO-18 | Rol sin permisos | GET /users/ | 403 | 403 | PASÓ |
| RO-19 | Rol sin permisos | GET /auth/me/ | 200 | 200 | PASÓ |
| RO-20 | Rol sin permisos | GET /datasets/<id>/versions/ | 403 | 403 | PASÓ |
| RO-21 | Rol sin permisos | POST /datasets/<id>/versions/ | 403 | 403 | PASÓ |
| RO-22 | Rol solo lectura | GET /datasets/ | 200 | 200 | PASÓ |
| RO-23 | Rol solo lectura | GET /datasets/<id>/ | 200 | 200 | PASÓ |
| RO-24 | Rol solo lectura | POST /datasets/ | 403 | 403 | PASÓ |
| RO-25 | Rol solo lectura | PATCH /datasets/<id>/ | 403 | 403 | PASÓ |
| RO-26 | Rol solo lectura | DELETE /datasets/<id>/ | 403 | 403 | PASÓ |
| RO-27 | Rol solo lectura | GET /users/ | 403 | 403 | PASÓ |

**40 de 40 casos pasaron.**
