import logging

from django.conf import settings
from django.core.mail import send_mail

from .models import Notification

logger = logging.getLogger('properties.notifications')


def notify_user(user, title, message, email_subject=None):
    notification = Notification.objects.create(user=user, title=title, message=message)
    if user.email:
        try:
            send_mail(
                email_subject or title,
                message,
                settings.DEFAULT_FROM_EMAIL,
                [user.email],
                fail_silently=False,
            )
        except Exception:
            logger.exception('Notification email failed for user %s', user.pk)
    return notification
