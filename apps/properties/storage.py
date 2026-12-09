from django.conf import settings
from django.core.files.storage import default_storage
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class PropertyImageStorage(Storage):
    def _backend(self):
        if settings.CLOUDINARY_STORAGE_ENABLED:
            from cloudinary_storage.storage import MediaCloudinaryStorage

            return MediaCloudinaryStorage()
        return default_storage

    def _open(self, name, mode="rb"):
        return self._backend().open(name, mode)

    def _save(self, name, content):
        return self._backend().save(name, content)

    def delete(self, name):
        return self._backend().delete(name)

    def exists(self, name):
        return self._backend().exists(name)

    def listdir(self, path):
        return self._backend().listdir(path)

    def size(self, name):
        return self._backend().size(name)

    def url(self, name):
        return self._backend().url(name)

    def path(self, name):
        return self._backend().path(name)
