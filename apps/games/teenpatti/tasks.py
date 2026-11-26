"""
Asynchronous Celery Tasks for Teen Patti.
Gracefully supports environments where Celery is not installed.
"""
from datetime import timedelta
from django.utils import timezone

try:
    from celery import shared_task
except ImportError:  # Fallback decorator if celery isn't installed in dev venv
    def shared_task(fn):
        return fn


@shared_task
def cleanup_expired_teenpatti_rounds(expiry_minutes: int = 30) -> int:
    """Cancels stale waiting/betting rounds and refunds locked funds."""
    from ..models import TeenPattiRound, TeenPattiPlayer
    from ..constants import TeenPattiRoundStatus, TeenPattiPlayerStatus
    from ..services.wallet_lock_service import TeenPattiWalletService

    cutoff = timezone.now() - timedelta(minutes=expiry_minutes)
    stale_rounds = TeenPattiRound.objects.filter(
        status__in=[TeenPattiRoundStatus.WAITING, TeenPattiRoundStatus.BETTING],
        created_at__lt=cutoff,
    )
    cancelled_count = 0
    for r in stale_rounds:
        players = TeenPattiPlayer.objects.filter(round=r).select_related('user')
        for p in players:
            if p.locked_amount > 0:
                TeenPattiWalletService.refund_locked_funds(
                    user=p.user,
                    amount=p.locked_amount,
                    reference_id=f"TP-REFUND-{r.round_code}",
                    description=f"Expired Teen Patti Round Refund ({r.round_code})",
                )
        r.status = TeenPattiRoundStatus.CANCELLED
        r.completed_at = timezone.now()
        r.save(update_fields=['status', 'completed_at', 'updated_at'])
        cancelled_count += 1
    return cancelled_count

