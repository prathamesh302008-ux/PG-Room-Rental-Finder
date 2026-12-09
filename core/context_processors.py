from django.conf import settings


def map_config(request):
    return {'MAP_TILE_URL': settings.MAP_TILE_URL}
