"""Listes paginées — convention `django-angular@3`, contrat socle-v3 I2.

Pagination par défaut de toute liste DRF (`REST_FRAMEWORK['DEFAULT_PAGINATION_CLASS']`) :
`?page=` (à partir de 1), 50 éléments par page, `?taille=` pour en demander jusqu'à 200 (listes
de choix). Corps : `{"count", "next", "previous", "results"}`. Une page hors limite rend un 404
`{"detail", "code": "not_found"}` (api/erreurs.py).
"""
from rest_framework.pagination import PageNumberPagination


class Pagination(PageNumberPagination):
    page_size = 50
    page_query_param = 'page'
    page_size_query_param = 'taille'
    max_page_size = 200
