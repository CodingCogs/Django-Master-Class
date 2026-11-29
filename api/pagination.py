from rest_framework.pagination import CursorPagination, PageNumberPagination


class DefaultPagination(PageNumberPagination): # /?page=3&page_size=50
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class ReviewCursorPagination(CursorPagination):
    page_size = 20
    ordering = ("-created_at", "-id")


