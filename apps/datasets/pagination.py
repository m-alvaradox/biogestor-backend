from rest_framework.pagination import PageNumberPagination

from apps.core.pagination import keyset_page


class DatasetPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


def paginate_dataset_versions(queryset, params, dataset_id):
    return keyset_page(
        queryset, params, salt="biogestor.dataset-versions.cursor", scope=(dataset_id,)
    )
