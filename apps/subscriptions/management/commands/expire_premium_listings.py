from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.properties.models import Property
from apps.subscriptions.models import OwnerSubscription


class Command(BaseCommand):
    help = "Expire premium subscriptions and refresh featured properties."

    def handle(self, *args, **options):
        now = timezone.now()
        with transaction.atomic():
            expired = list(
                OwnerSubscription.objects.select_for_update()
                .filter(status="ACTIVE", end_date__lte=now)
                .values_list("owner_id", flat=True)
            )
            OwnerSubscription.objects.filter(
                status="ACTIVE",
                end_date__lte=now,
            ).update(status="EXPIRED")

            owners_to_refresh = set(expired)
            owners_to_refresh.update(
                OwnerSubscription.objects.filter(
                    status="ACTIVE",
                    start_date__lte=now,
                    end_date__gt=now,
                ).values_list("owner_id", flat=True)
            )
            featured_count = 0
            for owner_id in owners_to_refresh:
                premium = (
                    OwnerSubscription.objects.filter(
                        owner_id=owner_id,
                        status="ACTIVE",
                        start_date__lte=now,
                        end_date__gt=now,
                        plan__is_premium=True,
                    )
                    .select_related("plan")
                    .order_by("-end_date")
                    .first()
                )
                owner_properties = Property.objects.filter(
                    owner_id=owner_id,
                )
                properties = owner_properties.filter(
                    approval_status="APPROVED",
                )
                owner_properties.update(is_featured=False)
                if premium:
                    ids = list(
                        properties.order_by("-created_at").values_list(
                            "pk",
                            flat=True,
                        )[:premium.plan.property_limit]
                    )
                    featured_count += len(ids)
                    Property.objects.filter(pk__in=ids).update(
                        is_featured=True
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f"Expired {len(expired)} subscription(s); "
                f"featured {featured_count} approved property listing(s)."
            )
        )
