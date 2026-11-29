from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db.models import Count

from shop.models import Customer


class Command(BaseCommand):
    help = "Create login accounts for the customers with the most orders."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=5)
        parser.add_argument("--password", default="demo-pass-123")

    def handle(self, *args, count, password, **options):
        User = get_user_model()
        customers = (
            Customer.objects.filter(user__isnull=True)
            .annotate(n_orders=Count("orders"))
            .order_by("-n_orders")[:count]
        )
        for customer in customers:
            user = User.objects.create_user(
                username=customer.email.split("@")[0],
                email=customer.email,
                password=password,
                first_name=customer.first_name,
                last_name=customer.last_name,
            )
            customer.user = user
            customer.save(update_fields=["user"])
            self.stdout.write(f"{user.username:<30} -> customer #{customer.pk} ({customer.n_orders} orders)")