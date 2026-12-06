
from django.utils.text import slugify
from django.utils import timezone


def generate_unique_slug(model, value):
    base_slug = slugify(value) or "item"
    slug = base_slug
    counter = 1

    while model.objects.filter(slug=slug).exists():
        slug = f"{base_slug}-{counter}"
        counter += 1

    return slug


def calculate_refund_amount(token_amount, move_in_date, cancellation_date=None):
    cancellation_date = cancellation_date or timezone.localdate()

    days_remaining = (move_in_date - cancellation_date).days

    if days_remaining <= 2:
        return 0

    if days_remaining > 2:
        return token_amount * 0.90

    return token_amount
