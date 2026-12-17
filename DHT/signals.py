from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import UserProfile


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def ensure_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.create(
            user=instance,
            role=UserProfile.ADMINISTRATOR if instance.is_superuser else UserProfile.VIEWER,
        )
    elif instance.is_superuser:
        UserProfile.objects.filter(user=instance).update(role=UserProfile.ADMINISTRATOR)
