import uuid
from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import User, UserProfile
from apps.wallets.models import Wallet
from apps.agents.models import AgentProfile
from apps.notifications.services import NotificationService


@receiver(post_save, sender=User)
def create_related_user_entities(sender, instance, created, **kwargs):
    """
    Automatically provisions wallet, role-specific profile, and registration notification when a user is registered.
    """
    if created:
        # 1. Provision a wallet for every user
        Wallet.objects.get_or_create(user=instance)

        # 2. Provision role-specific profiles
        if instance.role == User.Role.USER:
            UserProfile.objects.get_or_create(user=instance)
        elif instance.role == User.Role.AGENT:
            # Generate a unique agent referral code
            short_code = f"AG{instance.id:04d}{uuid.uuid4().hex[:4].upper()}"
            AgentProfile.objects.get_or_create(
                user=instance,
                defaults={'agent_code': short_code}
            )

        # 3. Dispatch Registration Success Notification
        try:
            NotificationService.notify_registration_success(instance)
        except Exception:
            pass

