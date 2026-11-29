import django_filters as filters

from catalog.models import Book


class BookFilter(filters.FilterSet):
    min_price = filters.NumberFilter(field_name="price", lookup_expr="gte")
    max_price = filters.NumberFilter(field_name="price", lookup_expr="lte")
    published_after = filters.DateFilter(field_name="published_date", lookup_expr="gte")
    published_before = filters.DateFilter(field_name="published_date", lookup_expr="lte")
    category = filters.CharFilter(field_name="category__slug")
    parent_category = filters.CharFilter(field_name="category__parent__slug")
    author = filters.NumberFilter(field_name="authors")
    tag = filters.CharFilter(field_name="tags__name")
    in_stock = filters.BooleanFilter(method="filter_in_stock")

    class Meta:
        model = Book
        fields = ["publisher"]

    def filter_in_stock(self, queryset, name, value):
        return queryset.filter(stock__gt=0) if value else queryset.filter(stock=0)
