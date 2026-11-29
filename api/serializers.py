from django.db import transaction
from django.db.models import F
from rest_framework import serializers

from catalog.models import Author, Book, Category, Publisher
from shop.models import Order, OrderItem, Review


class PublisherSerializer(serializers.ModelSerializer):
    class Meta:
        model = Publisher
        fields = ["id", "name", "country", "founded_year", "website"]


class CategorySerializer(serializers.ModelSerializer):
    parent = serializers.StringRelatedField()
    book_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "parent", "book_count"]


class AuthorSerializer(serializers.ModelSerializer):
    book_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Author
        fields = ["id", "first_name", "last_name", "full_name", "country", "book_count"]


class AuthorShortSerializer(serializers.ModelSerializer):
    class Meta:
        model = Author
        fields = ["id", "full_name"]


# --- Books: one shape for lists, a richer one for detail, a flat one for writes ---

class BookListSerializer(serializers.ModelSerializer):
    publisher = serializers.StringRelatedField()
    category = serializers.StringRelatedField()
    authors = serializers.StringRelatedField(many=True)
    avg_rating = serializers.FloatField(read_only=True)
    review_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Book
        fields = [
            "id", "title", "isbn", "price", "stock",
            "publisher", "category", "authors",
            "avg_rating", "review_count",
        ]


class BookDetailSerializer(BookListSerializer):
    publisher = PublisherSerializer()
    category = CategorySerializer()
    authors = AuthorShortSerializer(many=True)
    tags = serializers.SlugRelatedField(many=True, read_only=True, slug_field="name")

    class Meta(BookListSerializer.Meta):
        fields = BookListSerializer.Meta.fields + [
            "pages", "published_date", "description", "tags", "cover",   # drop "cover" if you skipped chapter 7
        ]


class BookWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Book
        fields = [
            "id", "title", "isbn", "publisher", "category", "authors", "tags",
            "price", "cost", "stock", "pages", "published_date", "is_active", "description",
        ]

    def validate(self, attrs):
        # On PATCH only some fields arrive: fall back to the current values.
        price = attrs.get("price", getattr(self.instance, "price", None))
        cost = attrs.get("cost", getattr(self.instance, "cost", None))
        if price is not None and cost is not None and price < cost:
            raise serializers.ValidationError({"price": "Price cannot be lower than cost."})
        return attrs


class BookStatsSerializer(serializers.Serializer):
    avg_rating = serializers.FloatField(allow_null=True)
    review_count = serializers.IntegerField()
    stars_1 = serializers.IntegerField()
    stars_2 = serializers.IntegerField()
    stars_3 = serializers.IntegerField()
    stars_4 = serializers.IntegerField()
    stars_5 = serializers.IntegerField()
    units_sold = serializers.IntegerField()


# --- Reviews -------------------------------------------------------------------

class ReviewSerializer(serializers.ModelSerializer):
    customer = serializers.StringRelatedField(read_only=True)
    book = serializers.PrimaryKeyRelatedField(queryset=Book.objects.filter(is_active=True))

    class Meta:
        model = Review
        fields = ["id", "book", "customer", "rating", "title", "body", "created_at"]
        read_only_fields = ["created_at"]

    def validate_book(self, book):
        if self.instance and book != self.instance.book:
            raise serializers.ValidationError("You cannot move a review to another book.")
        return book

    def validate(self, attrs):
        if self.instance is None:
            customer = self.context["request"].user.customer
            if Review.objects.filter(book=attrs["book"], customer=customer).exists():
                raise serializers.ValidationError("You already reviewed this book.")
        return attrs


# --- Orders: nested writable serializer --------------------------------------

class OrderItemSerializer(serializers.ModelSerializer):
    book = serializers.PrimaryKeyRelatedField(queryset=Book.objects.filter(is_active=True))
    book_title = serializers.CharField(source="book.title", read_only=True)

    class Meta:
        model = OrderItem
        fields = ["book", "book_title", "quantity", "unit_price"]
        read_only_fields = ["unit_price"]
        extra_kwargs = {"quantity": {"min_value": 1, "max_value": 20}}


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True)
    total = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Order
        fields = ["id", "status", "shipping_city", "created_at", "items", "total"]
        read_only_fields = ["status", "created_at"]
        extra_kwargs = {"shipping_city": {"required": False}}

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("An order needs at least one item.")
        book_ids = [item["book"].pk for item in items]
        if len(book_ids) != len(set(book_ids)):
            raise serializers.ValidationError("Each book can appear only once per order.")
        return items

    @transaction.atomic
    def create(self, validated_data):
        items = validated_data.pop("items")
        customer = validated_data["customer"]           # passed by perform_create
        validated_data.setdefault("shipping_city", customer.city)
        order = Order.objects.create(**validated_data)

        for item in items:
            book, qty = item["book"], item["quantity"]
            # Chapter 6: atomic, race-free stock decrement with F().
            updated = (Book.objects
                       .filter(pk=book.pk, stock__gte=qty)
                       .update(stock=F("stock") - qty))
            if not updated:
                # Raising inside atomic() rolls back the order and earlier decrements.
                raise serializers.ValidationError(
                    {"items": f"Not enough stock for '{book.title}'."}
                )
            OrderItem.objects.create(order=order, book=book, quantity=qty, unit_price=book.price)

        order.total = sum(i.quantity * i.unit_price for i in order.items.all())
        return order


# --- /me -------------------------------------------------------------------------

class CustomerStatsSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    city = serializers.CharField()
    is_vip = serializers.BooleanField()
    orders = serializers.IntegerField()
    spent = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)


class MeSerializer(serializers.Serializer):
    username = serializers.CharField()
    email = serializers.EmailField()
    is_staff = serializers.BooleanField()
    customer = CustomerStatsSerializer(allow_null=True)
