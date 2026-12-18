# S4-19 · Esquema de experimentos y resultados

Cada experimento conserva la versión exacta del modelo, las versiones de
datasets de la evaluación y el perfil de BioGestor que remitió el resultado.
Las métricas se guardan como valores individuales vinculados a sus definiciones.
El esquema y las decisiones de persistencia se comparten con S4-20 para su
ratificación en revisión. [S4-19](https://github.com/m-alvaradox/biogestor-backend/issues/59) · [S4-20](https://github.com/m-alvaradox/biogestor-backend/issues/60)

## Entidades

| Entidad | Campos y relaciones |
| --- | --- |
| `Experiment` | UUID, `external_id` obligatorio de hasta 150 caracteres, `name` de hasta 255, FK a `ModelVersion` y a `User` mediante `submitted_by`. `status` admite `completed` (predeterminado) o `failed`. `executed_at` es opcional y `received_at` se registra al crear la fila. `duration_seconds` es opcional, decimal de precisión 14 y escala 3. `metadata` es JSON opcional. |
| `ExperimentDataset` | UUID, FK a `Experiment` y a `DatasetVersion`. `usage` es texto opcional de hasta 20 caracteres. Se accede por `experiment.dataset_usages`. |
| `MetricValue` | UUID, FK a `Experiment` y a `MetricDefinition`, `value` escalar JSONB y `created_at` registrado al crear la fila. Se accede por `experiment.metric_values` y `definition.metric_values`. |

Las FK conservan las referencias a las filas originales. El ORM protege de
borrado la versión del modelo, la versión del dataset, el remitente y la
definición de métrica mientras estén referenciados. El experimento es dueño de
sus relaciones con datasets y valores. [Modelo entidad-relación](https://github.com/m-alvaradox/biogestor-docs/blob/03d087c887310902aef98c1a171b15721428e2aa/04%20-%20Modelo%20Entidad%20Relacion.md#35-experimentos)

## Restricciones aplicadas

- Un remitente puede utilizar cada `external_id` una vez. Dos remitentes pueden utilizar el mismo identificador. La duración, si se informa, debe ser mayor o igual a cero.
- Cada experimento conserva al menos una versión de dataset al confirmar la transacción. Puede relacionar varias, con una fila por par de experimento y versión de dataset. El uso describe el papel del dataset en esa ejecución. Por ejemplo, `test` identifica el dataset de evaluación. El vínculo es independiente de los datos de entrenamiento de la versión del modelo.
- Cada experimento registra como máximo un valor por definición. La definición debe pertenecer al modelo evaluado. `integer` admite un número integral, `decimal` un número, `string` una cadena y `boolean` un booleano.
- PostgreSQL protege la versión evaluada cuando ya tiene valores. También bloquea cambios de modelo, clave, tipo o unidad en una definición con resultados. Los cambios descriptivos y la desactivación de la definición siguen disponibles.
- Las métricas históricas de `ModelVersion.metrics` se conservan en su JSON. Los nuevos registros experimentales guardan los valores en `MetricValue`.

[Modelo de datos de experimentos](https://github.com/m-alvaradox/biogestor-docs/blob/03d087c887310902aef98c1a171b15721428e2aa/02%20-%20Especificaci%C3%B3n%20T%C3%A9cnica.md#11-modelo-de-datos-experimentos)

`seed_data` registra los ejemplos sintéticos del comando con las mismas relaciones.
Los resultados experimentales de demostración usan sus propios datos de entrada.

## Registro y consulta desde el ORM

Crear el experimento, sus datasets y sus valores dentro de un mismo bloque
`transaction.atomic()`. La comprobación del mínimo de datasets se difiere
hasta el final de la transacción.

```python
from django.db import transaction

from apps.experiments.models import Experiment


def record_evaluation(*, model_version, submitted_by, dataset_version, metric_definition):
    with transaction.atomic():
        experiment = Experiment.objects.create(
            external_id="run-2026-001",
            name="Evaluación de audio",
            model_version=model_version,
            submitted_by=submitted_by,
        )
        experiment.dataset_usages.create(dataset_version=dataset_version, usage="test")
        experiment.metric_values.create(metric_definition=metric_definition, value=2.8)
    return experiment


report = (
    Experiment.objects.select_related("model_version", "submitted_by")
    .prefetch_related("dataset_usages__dataset_version", "metric_values__metric_definition")
    .get(pk=experiment_id)
)
```

El ejemplo parte de referencias existentes y usa una definición `decimal`
del modelo evaluado.

## Contrato para S4-20

El endpoint de ingestión utiliza `dataset_usages` para las referencias exactas
de datasets y resuelve cada clave de `metrics` contra las definiciones del
modelo evaluado. El modelo ofrece `matches_metric_type` para validar los escalares antes de guardar. El remitente se obtiene del token de integración. S4-20
valida el estado activo del remitente y acuerda el tratamiento de las métricas
obligatorias, la política de inmutabilidad y la comparación de contenido para
responder a reintentos y conflictos sobre `(submitted_by, external_id)`. [Contrato de recepción](https://github.com/m-alvaradox/biogestor-docs/blob/03d087c887310902aef98c1a171b15721428e2aa/02%20-%20Especificaci%C3%B3n%20T%C3%A9cnica.md#18-contrato-de-recepci%C3%B3n-de-experimentos)

## Verificación en PostgreSQL

```bash
docker compose run --rm backend python manage.py makemigrations --check --dry-run
docker compose run --rm backend python manage.py migrate --noinput
docker compose run --rm backend python manage.py test apps.experiments
```
