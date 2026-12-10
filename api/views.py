from django.db.models import Avg, Count, F, Prefetch, Q, Sum
from django.db import transaction
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Author, Book, Category, Publisher
from shop.models import Order, OrderItem, Review

from .filters import BookFilter
from .pagination import ReviewCursorPagination
from .permissions import IsAdminOrReadOnly, IsCustomer, IsOwnerOrReadOnly
from . import serializers as s


class BookViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAdminOrReadOnly]
    filterset_class = BookFilter
    search_fields = ["title", "isbn", "authors__last_name", "publisher__name"]
    ordering_fields = ["title", "price", "published_date", "avg_rating", "review_count"]
    ordering = ["title"]

    def get_queryset(self):
        qs = Book.objects.all()
        if not self.request.user.is_staff:
            qs = qs.filter(is_active=True)

        if self.action in ("list", "retrieve", "top_rated"):
            qs = (
                qs.select_related("publisher", "category__parent")
                .prefetch_related("authors")
                .annotate(
                    avg_rating=Avg("reviews__rating"),
                    # distinct=True: search/filters on authors add a JOIN (chapter 6 trap)
                    review_count=Count("reviews", distinct=True),
                )
            )
        if self.action == "retrieve":
            qs = qs.prefetch_related("tags")
        return qs

    def get_serializer_class(self):
        if self.action in ("list", "top_rated"):
            return s.BookListSerializer
        if self.action == "retrieve":
            return s.BookDetailSerializer
        return s.BookWriteSerializer

    @action(detail=False, pagination_class=None, filter_backends=[])
    def top_rated(self, request):
        books = self.get_queryset().filter(review_count__gte=10).order_by("-avg_rating")[:10]
        return Response(self.get_serializer(books, many=True).data)

    @extend_schema(responses=s.BookStatsSerializer)
    @action(detail=True)
    def stats(self, request, pk=None):
        book = self.get_object()
        reviews = book.reviews.aggregate(
            avg_rating=Avg("rating"),
            review_count=Count("id"),
            **{f"stars_{n}": Count("id", filter=Q(rating=n)) for n in range(1, 6)},
        )
        sold = (book.order_items
                .exclude(order__status=Order.Status.CANCELLED)
                .aggregate(units=Sum("quantity")))
        data = {**reviews, "units_sold": sold["units"] or 0}
        return Response(s.BookStatsSerializer(data).data)


class AuthorViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Author.objects.annotate(book_count=Count("books"))
    serializer_class = s.AuthorSerializer
    search_fields = ["first_name", "last_name"]
    ordering_fields = ["last_name", "book_count"]
    filterset_fields = ["country"]


class PublisherViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Publisher.objects.all()
    serializer_class = s.PublisherSerializer
    search_fields = ["name"]
    filterset_fields = ["country"]


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.select_related("parent").annotate(book_count=Count("books"))
    serializer_class = s.CategorySerializer
    pagination_class = None          # 33 rows, a dropdown needs all of them
    filterset_fields = ["parent"]


class ReviewViewSet(viewsets.ModelViewSet):
    queryset = Review.objects.select_related("customer", "book")
    serializer_class = s.ReviewSerializer
    permission_classes = [IsAuthenticatedOrReadOnly, IsCustomer, IsOwnerOrReadOnly]
    pagination_class = ReviewCursorPagination
    filter_backends = [DjangoFilterBackend]      # cursor pagination owns the ordering
    filterset_fields = ["book", "rating"]

    def perform_create(self, serializer):
        serializer.save(customer=self.request.user.customer)


class OrderViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """No update/delete: orders change only through actions like cancel."""

    serializer_class = s.OrderSerializer
    permission_classes = [IsAuthenticated, IsCustomer]
    filterset_fields = ["status"]
    ordering_fields = ["created_at", "total"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):     # schema generation has no real user
            return Order.objects.none()
        return (
            Order.objects.filter(customer__user=self.request.user)
            .annotate(total=Sum(F("items__quantity") * F("items__unit_price")))
            .prefetch_related(Prefetch("items", queryset=OrderItem.objects.select_related("book")))
        )

    def perform_create(self, serializer):
        serializer.save(customer=self.request.user.customer)

    @extend_schema(request=None, responses=s.OrderSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        order = self.get_object()
        if order.status not in (Order.Status.PENDING, Order.Status.PAID):
            return Response(
                {"detail": f"A {order.status} order cannot be cancelled."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        with transaction.atomic():
            for item in order.items.all():
                Book.objects.filter(pk=item.book_id).update(stock=F("stock") + item.quantity)
            order.status = Order.Status.CANCELLED
            order.save(update_fields=["status"])
        return Response(self.get_serializer(order).data)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=s.MeSerializer)
    def get(self, request):
        user = request.user
        customer = getattr(user, "customer", None)
        data = {"username": user.username, "email": user.email,
                "is_staff": user.is_staff, "customer": None}
        if customer:
            stats = customer.orders.exclude(status=Order.Status.CANCELLED).aggregate(
                orders=Count("id", distinct=True),
                spent=Sum(F("items__quantity") * F("items__unit_price")),
            )
            data["customer"] = {"id": customer.id, "name": str(customer), "city": customer.city,
                                "is_vip": customer.is_vip, **stats}
        return Response(s.MeSerializer(data).data)
