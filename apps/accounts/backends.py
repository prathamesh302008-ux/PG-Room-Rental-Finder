from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class EmailOrUsernameBackend(ModelBackend):
    def authenticate(
        self,
        request,
        username=None,
        password=None,
        email=None,
        **kwargs,
    ):
        if password is None:
            return None

        UserModel = get_user_model()
        if email is not None:
            identifier = email.strip()
            lookup = {"email__iexact": identifier}
        else:
            identifier = username or kwargs.get(UserModel.USERNAME_FIELD)
            if not identifier:
                UserModel().set_password(password)
                return None
            lookup = {UserModel.USERNAME_FIELD: identifier}

        try:
            user = (
                UserModel._default_manager.get(**lookup)
                if email is not None
                else UserModel._default_manager.get_by_natural_key(identifier)
            )
        except (
            UserModel.DoesNotExist,
            UserModel.MultipleObjectsReturned,
        ):
            UserModel().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
