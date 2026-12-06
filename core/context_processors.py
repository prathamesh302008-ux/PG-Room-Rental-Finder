from django.conf import settings
from apps.accounts.models import User


def map_config(request):
    return {'MAP_TILE_URL': settings.MAP_TILE_URL}


def owner_registration_status(request):
    return {
        "owner_registration_open": (
            not request.user.is_authenticated
            and not User.objects.filter(role=User.Role.OWNER).exists()
        )
    }
