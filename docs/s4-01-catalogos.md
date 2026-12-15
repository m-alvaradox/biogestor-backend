# S4-01 · Catálogos y configuración de organización

El inventario se obtuvo en una base temporal limpia de PostgreSQL 17 después de ejecutar las migraciones de `develop` (`db1ad6e`) y S4-01 hasta `catalogs.0008_protect_catalog_hierarchy`.

## Campos y restricciones

| Campo | Tipo y regla |
| --- | --- |
| `CatalogEntry.id` | UUID y clave primaria. Las migraciones anteriores ya asignan UUID v5 estables a las etiquetas iniciales. |
| `CatalogEntry.category` | Texto de hasta 50 caracteres limitado a las siete categorías del catálogo. |
| `CatalogEntry.name` | Texto de hasta 100 caracteres, con contenido y sin espacios en los extremos. Nombre único por categoría y padre, incluso para entradas sin padre. |
| `CatalogEntry.parent_id` | Referencia protegida a `CatalogEntry`. Solo `model_subtype` admite y requiere padre, cuya categoría debe ser `model_type`. |
| `CatalogEntry.is_active` y `sort_order` | Indicador de actividad y prioridad de orden. Una etiqueta inactiva sigue disponible en sus referencias históricas. |
| `CatalogEntry.created_at` y `updated_at` | Fecha y hora de creación y de última actualización. |
| `OrganizationSettings.id` y `name` | Clave primaria `smallint`, restringida a `1`. Nombre de hasta 150 caracteres. El valor inicial es `BioDynamics`. |
| `OrganizationSettings.updated_by_id` y `updated_at` | Referencia opcional a `users.User` con `SET_NULL` y fecha de actualización. |

La `0006` crea `OrganizationSettings`. La `0007` inicializa su fila con `get_or_create`, que conserva un nombre configurado previamente. La `0008` verifica los padres existentes y refuerza el trigger de PostgreSQL. Un tipo con subtipos, incluidos los inactivos, conserva su categoría. El trigger también rechaza que un subtipo sea su propio padre.

## Inventario de etiquetas

Los UUID proceden de `catalogs.0002_seed_model_types`, `catalogs.0004_seed_model_statuses`, `catalogs.0005_seed_dataset_labels` y `ml_models.0015_model_type_subtype_taxonomy`. En los subtipos, el UUID v5 incorpora el UUID del padre. Los tipos legados `Classification`, `Regression`, `Detection`, `Segmentation` y `Tracking` figuran como activos en la base y el selector predeterminado los excluye. La taxonomía `Sin tipo histórico` y sus cinco subtipos están inactivos.

La base limpia contiene **37 etiquetas**, 6 de ellas inactivas. La carga de valores para `metric_unit` y `department` corresponde a S4-04. La transición de `User.dept` corresponde a S4-09.

| Categoría | Etiqueta | UUID | UUID del padre | Activa | Orden |
| --- | --- | --- | --- | :---: | ---: |
| `dataset_type` | Audio | `7fd97eed-e990-57d3-a272-f2e78422c034` | — | Sí | 10 |
| `dataset_type` | Imagen | `a8499c79-0799-5efc-a1cb-28db3fc0e646` | — | Sí | 20 |
| `dataset_type` | Video | `12979d68-331e-55e5-a8c8-ecf3b98b6382` | — | Sí | 30 |
| `dataset_type` | CSV | `ad6cc428-97be-5d7f-bee7-0cff83b06350` | — | Sí | 40 |
| `dataset_type` | Texto | `8c6773f2-75af-5e4b-8877-90934a96c6fe` | — | Sí | 50 |
| `dataset_type` | Otro | `db4f1953-2427-525b-a5cf-9644ef04d4ac` | — | Sí | 60 |
| `dataset_status` | Activo | `ce2aa804-6245-51ca-be96-7c237df7aa17` | — | Sí | 10 |
| `dataset_status` | Procesando | `68f91b0b-0dd1-5458-9131-5a5c65047a0f` | — | Sí | 20 |
| `dataset_status` | Archivado | `71daab21-2954-5e9c-9610-ab5fcc760fbd` | — | Sí | 30 |
| `dataset_status` | Error | `fbdbb8fd-47bb-5fb5-86ce-f929a2f1dff6` | — | Sí | 40 |
| `model_type` | Computacional | `0f1a1629-1c24-5e23-86ed-9f95bacaac69` | — | Sí | 0 |
| `model_type` | Estadístico | `882c3744-9ac7-5324-bc90-00510a2a7865` | — | Sí | 0 |
| `model_type` | Sin tipo histórico | `ef0dab30-1b61-502c-b5c6-485d31fe419e` | — | No | 0 |
| `model_type` | Classification | `a9a188fc-cbc6-5a2f-af57-fe579ff8e577` | — | Sí | 10 |
| `model_type` | Regression | `0b2d1e66-2cf5-5d94-a780-a1e36de72a18` | — | Sí | 20 |
| `model_type` | Detection | `450be8e2-b9c3-5dec-b76e-f3b040962277` | — | Sí | 30 |
| `model_type` | Segmentation | `9e2e7497-ea7d-5337-98ad-ee8158dfbe94` | — | Sí | 40 |
| `model_type` | Tracking | `6ccace0c-131c-501b-ac0c-5f04666f0b1a` | — | Sí | 50 |
| `model_subtype` | Clasificación | `3283774f-dd77-5b67-b2e3-1d991e7e8de2` | `882c3744-9ac7-5324-bc90-00510a2a7865` | Sí | 10 |
| `model_subtype` | Clasificación | `3892240b-f81e-54d1-b37c-b14c849cd7b9` | `0f1a1629-1c24-5e23-86ed-9f95bacaac69` | Sí | 10 |
| `model_subtype` | Clasificación | `8a412671-ee3e-55ab-ae5e-3f06f5573345` | `ef0dab30-1b61-502c-b5c6-485d31fe419e` | No | 10 |
| `model_subtype` | Regresión | `074d6df9-a74b-515e-9922-65d1d32e23e5` | `0f1a1629-1c24-5e23-86ed-9f95bacaac69` | Sí | 20 |
| `model_subtype` | Regresión | `1216f4c7-dcce-5607-a6d7-4ed35f480b84` | `882c3744-9ac7-5324-bc90-00510a2a7865` | Sí | 20 |
| `model_subtype` | Regresión | `51a831c3-56e7-5ded-b212-91e5bab94987` | `ef0dab30-1b61-502c-b5c6-485d31fe419e` | No | 20 |
| `model_subtype` | Detección | `10c82d81-91c0-5f12-b9c4-e22b9d681877` | `0f1a1629-1c24-5e23-86ed-9f95bacaac69` | Sí | 30 |
| `model_subtype` | Detección | `697ace30-2d6d-5977-b5eb-11723007183b` | `882c3744-9ac7-5324-bc90-00510a2a7865` | Sí | 30 |
| `model_subtype` | Detección | `6edaf47c-bffc-5998-8471-b9e7b917f586` | `ef0dab30-1b61-502c-b5c6-485d31fe419e` | No | 30 |
| `model_subtype` | Segmentación | `5759a58f-1a94-51de-924f-1521b7f5b80e` | `0f1a1629-1c24-5e23-86ed-9f95bacaac69` | Sí | 40 |
| `model_subtype` | Segmentación | `742eeebe-1ac7-552b-9524-235ec24ff451` | `ef0dab30-1b61-502c-b5c6-485d31fe419e` | No | 40 |
| `model_subtype` | Segmentación | `cba03566-a6bf-57a0-a7f6-96468cd06c1f` | `882c3744-9ac7-5324-bc90-00510a2a7865` | Sí | 40 |
| `model_subtype` | Seguimiento | `3d4a2683-96d1-553f-953a-b0eca35e1130` | `ef0dab30-1b61-502c-b5c6-485d31fe419e` | No | 50 |
| `model_subtype` | Seguimiento | `ba706459-680d-56c0-b962-3b72eef21615` | `882c3744-9ac7-5324-bc90-00510a2a7865` | Sí | 50 |
| `model_subtype` | Seguimiento | `ea87cdb7-681b-5708-819e-697546a2a45d` | `0f1a1629-1c24-5e23-86ed-9f95bacaac69` | Sí | 50 |
| `model_status` | Experimental | `81407774-ce8c-5f27-b6e8-7821fc2ad37f` | — | Sí | 10 |
| `model_status` | En evaluación | `074ba563-56d8-599b-8486-7b8b6dedd40b` | — | Sí | 20 |
| `model_status` | Aprobado | `f78d1a0d-df01-59fd-b0cb-8d8f29606f5c` | — | Sí | 30 |
| `model_status` | Obsoleto | `1bef95ea-1daa-5a87-b9bd-9754dd95805c` | — | Sí | 40 |

## Reproducción y verificación

En una instancia de PostgreSQL 17 con una base nueva, aplica la cadena de migraciones con `python manage.py migrate` y consulta el inventario:

```sql
SELECT category, name, id, parent_id, is_active, sort_order
FROM catalogs_catalogentry
ORDER BY category, sort_order, name, id;
```

Para verificar la conservación de UUID, jerarquía, estado y referencias del catálogo, ejecuta la prueba de actualización que crea registros sintéticos entre `0005` y `0008`:

```bash
python manage.py test apps.catalogs.tests.CatalogEntryMigrationTests.test_s4_01_upgrade_preserves_historical_catalog_references
```
