from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from catalog.models import Author, Book, Category, Publisher
from shop.models import Customer, Order

User = get_user_model()


class BookstoreAPITestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.publisher = Publisher.objects.create(name="Test Press", country="NL", founded_year=2000)
        cls.category = Category.objects.create(name="Programming", slug="programming")
        cls.authors = [
            Author.objects.create(first_name="Ada", last_name=f"Author{i}",
                                  email=f"a{i}@example.com", country="UK")
            for i in range(3)
        ]
        cls.books = []
        for i in range(25):
            book = Book.objects.create(
                title=f"{'Django' if i < 5 else 'Python'} Book {i:02d}", isbn=f"{i:013d}", publisher=cls.publisher,
                category=cls.category, price=Decimal("20.00"), cost=Decimal("8.00"),
                stock=5, pages=100, published_date="2020-01-01",
            )
            book.authors.set(cls.authors)
            cls.books.append(book)

        cls.user = User.objects.create_user("buyer", password="pass-12345")
        cls.customer = Customer.objects.create(
            first_name="Bea", last_name="Buyer", email="bea@example.com",
            city="Utrecht", country="NL", user=cls.user,
        )
        cls.other_user = User.objects.create_user("other", password="pass-12345")
        Customer.objects.create(first_name="Olaf", last_name="Other", email="olaf@example.com",
                                city="Gent", country="BE", user=cls.other_user)
        cls.staff = User.objects.create_user("staff", password="pass-12345", is_staff=True)

    def login(self, username, password="pass-12345"):
        response = self.client.post(reverse("token_obtain_pair"),
                                    {"username": username, "password": password})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")


class BookTests(BookstoreAPITestCase):
    def test_list_is_public_and_paginated(self):
        response = self.client.get(reverse("book-list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 25)
        self.assertEqual(len(response.data["results"]), 20)
        self.assertIsNotNone(response.data["next"])

    def test_list_query_count_does_not_grow(self):
        # count + books (with joins and annotations) + authors prefetch
        with self.assertNumQueries(3):
            self.client.get(reverse("book-list"))

    def test_filter_and_search(self):
        response = self.client.get(reverse("book-list"), {"search": "django", "max_price": "25"})
        self.assertEqual(response.data["count"], 5)

    def test_invalid_filter_value_is_400(self):
        response = self.client.get(reverse("book-list"), {"min_price": "cheap"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_anonymous_cannot_create(self):
        response = self.client.post(reverse("book-list"), {"title": "Nope"})
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_customer_cannot_create(self):
        self.login("buyer")
        response = self.client.post(reverse("book-list"), {"title": "Nope"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_staff_price_below_cost_is_rejected(self):
        self.login("staff")
        url = reverse("book-detail", args=[self.books[0].pk])
        response = self.client.patch(url, {"price": "5.00"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("price", response.data)


class OrderTests(BookstoreAPITestCase):
    def test_create_order_decrements_stock(self):
        self.login("buyer")
        book = self.books[0]
        response = self.client.post(
            reverse("order-list"),
            {"items": [{"book": book.pk, "quantity": 2}]},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["total"], "40.00")
        self.assertEqual(response.data["shipping_city"], "Utrecht")
        book.refresh_from_db()
        self.assertEqual(book.stock, 3)

    def test_not_enough_stock_rolls_back_everything(self):
        self.login("buyer")
        first, second = self.books[0], self.books[1]
        response = self.client.post(
            reverse("order-list"),
            {"items": [{"book": first.pk, "quantity": 2}, {"book": second.pk, "quantity": 9}]},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        first.refresh_from_db()
        self.assertEqual(first.stock, 5)                   # first decrement was rolled back
        self.assertEqual(Order.objects.count(), 0)

    def test_customers_only_see_their_own_orders(self):
        self.login("buyer")
        response = self.client.post(reverse("order-list"),
                                    {"items": [{"book": self.books[0].pk, "quantity": 1}]},
                                    format="json")
        order_id = response.data["id"]

        self.login("other")
        self.assertEqual(self.client.get(reverse("order-list")).data["count"], 0)
        response = self.client.get(reverse("order-detail", args=[order_id]))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_cancel_restores_stock(self):
        self.login("buyer")
        book = self.books[0]
        order_id = self.client.post(reverse("order-list"),
                                    {"items": [{"book": book.pk, "quantity": 3}]},
                                    format="json").data["id"]
        response = self.client.post(reverse("order-cancel", args=[order_id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "cancelled")
        book.refresh_from_db()
        self.assertEqual(book.stock, 5)


class ReviewTests(BookstoreAPITestCase):
    def test_one_review_per_book(self):
        self.login("buyer")
        payload = {"book": self.books[0].pk, "rating": 5, "title": "Great", "body": "Loved it"}
        self.assertEqual(self.client.post(reverse("review-list"), payload).status_code, 201)
        self.assertEqual(self.client.post(reverse("review-list"), payload).status_code, 400)

    def test_only_owner_can_edit(self):
        self.login("buyer")
        review_id = self.client.post(
            reverse("review-list"),
            {"book": self.books[0].pk, "rating": 4, "title": "Good", "body": "Nice"},
        ).data["id"]

        self.login("other")
        response = self.client.patch(reverse("review-detail", args=[review_id]), {"rating": 1})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
