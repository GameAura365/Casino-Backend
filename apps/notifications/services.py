"""
Centralized Notification Service.
Handles in-app notification persistence, event classification, and real-time delivery
via Django Channels & Redis to the specific target user (Requirement 2, 7, 8, 9).
"""
import logging
from decimal import Decimal
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db.models import QuerySet
from django.utils import timezone

from .models import Notification

User = get_user_model()
logger = logging.getLogger(__name__)


class NotificationService:
    """
    Centralized service for dispatching in-app alerts and real-time WebSocket notifications.
    """

    @classmethod
    def send_realtime_push(cls, user_id, notification_payload=None):
        """
        Pushes notification JSON to user's isolated channel group `user_{user_id}` via Channels/Redis.
        Ensures notifications are sent only to the correct user (Requirement 9).
        Supports either user ID integer or User model instance.
        """
        try:
            target_id = user_id.id if hasattr(user_id, 'id') else int(user_id)
            if hasattr(notification_payload, 'to_dict'):
                payload = notification_payload.to_dict()
            elif isinstance(notification_payload, dict):
                payload = notification_payload
            else:
                payload = {"data": str(notification_payload)}

            channel_layer = get_channel_layer()
            if channel_layer:
                group_name = f"user_{target_id}"
                async_to_sync(channel_layer.group_send)(
                    group_name,
                    {
                        "type": "notification.message",
                        "notification": payload
                    }
                )
                # Also push to agent group if recipient is an agent
                agent_group = f"agent_{target_id}"
                async_to_sync(channel_layer.group_send)(
                    agent_group,
                    {
                        "type": "notification.message",
                        "notification": payload
                    }
                )
        except Exception as e:
            # Safe degradation: do not break database transaction if real-time push fails
            logger.warning(f"Real-time notification push failed for user {user_id}: {e}")

    @classmethod
    def create_notification(
        cls,
        user: User,
        title: str,
        message: str,
        notification_type: str = Notification.NotificationType.SYSTEM,
        event_type: str = None,
        category: str = None,
        data: dict = None
    ) -> Notification:
        """
        Core factory: creates and persists an in-app Notification record in the DB
        and pushes it in real-time over WebSocket.
        """
        # Auto-infer event_type if omitted
        if not event_type:
            event_type = cls._infer_event_type(title, message, notification_type)

        # Auto-infer category if omitted
        if not category:
            category = cls._infer_category(event_type, notification_type)

        data = data or {}

        notification = Notification.objects.create(
            user=user,
            title=title[:150],
            message=message,
            notification_type=notification_type,
            event_type=event_type,
            category=category,
            data=data
        )

        # Requirement 8 & 9: Real-time delivery to the exact user
        cls.send_realtime_push(user.id, notification.to_dict())

        return notification

    @classmethod
    def notify_admins(
        cls,
        title: str,
        message: str,
        notification_type: str = Notification.NotificationType.SYSTEM,
        event_type: str = Notification.EventType.SYSTEM,
        category: str = Notification.Category.SYSTEM,
        data: dict = None
    ) -> list[Notification]:
        """
        Dispatches notification to all active administrators.
        """
        admins = User.objects.filter(role=User.Role.ADMIN, is_active=True)
        notifications = []
        for admin in admins:
            n = cls.create_notification(
                user=admin,
                title=title,
                message=message,
                notification_type=notification_type,
                event_type=event_type,
                category=category,
                data=data
            )
            notifications.append(n)
        return notifications

    # -------------------------------------------------------------------------
    # Dedicated Semantic Event Dispatchers
    # -------------------------------------------------------------------------

    @classmethod
    def notify_registration_success(cls, user: User) -> Notification:
        """
        Event: Registration success.
        Sent when a new player or agent registers successfully.
        """
        role_label = user.get_role_display() if hasattr(user, 'get_role_display') else 'User'
        return cls.create_notification(
            user=user,
            title="Registration Successful",
            message=f"Welcome to the platform, {user.username}! Your {role_label} account has been registered successfully.",
            event_type=Notification.EventType.REGISTRATION_SUCCESS,
            category=Notification.Category.ACCOUNT,
            notification_type=Notification.NotificationType.SYSTEM,
            data={"user_id": user.id, "username": user.username, "role": user.role}
        )

    @classmethod
    def notify_user_coin_purchase_request(cls, purchase_request) -> tuple[Notification, Notification]:
        """
        Event: User coin purchase request.
        Notifies both the assigned agent (for payment verification) and the requesting user (acknowledgment).
        """
        user = purchase_request.user
        agent = purchase_request.agent
        amount = purchase_request.amount
        req_id = getattr(purchase_request, 'request_id', purchase_request.id)

        # 1. Notify Agent
        n_agent = cls.create_notification(
            user=agent,
            title="New User Coin Purchase Request",
            message=f"Player '{user.username}' requested {amount} coins via {purchase_request.payment_mode}. Request #{req_id}.",
            event_type=Notification.EventType.USER_COIN_PURCHASE_REQUEST,
            category=Notification.Category.WALLET,
            notification_type=Notification.NotificationType.TRANSACTION,
            data={
                "request_id": req_id,
                "user_id": user.id,
                "username": user.username,
                "amount": str(amount),
                "payment_mode": purchase_request.payment_mode,
                "payment_reference": purchase_request.payment_reference
            }
        )

        # 2. Acknowledge User
        n_user = cls.create_notification(
            user=user,
            title="Coin Purchase Request Submitted",
            message=f"Your purchase request #{req_id} for {amount} coins was submitted to Agent '{agent.username}'. Awaiting payment verification.",
            event_type=Notification.EventType.USER_COIN_PURCHASE_REQUEST,
            category=Notification.Category.WALLET,
            notification_type=Notification.NotificationType.TRANSACTION,
            data={
                "request_id": req_id,
                "agent_id": agent.id,
                "agent_username": agent.username,
                "amount": str(amount)
            }
        )

        return n_agent, n_user

    @classmethod
    def notify_agent_purchase_decision(
        cls,
        purchase_request,
        approved: bool,
        agent_user: User = None,
        reason: str = ""
    ) -> Notification:
        """
        Event: Agent purchase approval or rejection.
        Notifies user of approval/credit or rejection reason.
        """
        user = purchase_request.user
        agent = agent_user or purchase_request.agent
        amount = purchase_request.amount
        req_id = getattr(purchase_request, 'request_id', purchase_request.id)

        if approved:
            return cls.create_notification(
                user=user,
                title="Coin Purchase Approved",
                message=f"Your purchase request #{req_id} for {amount} coins was approved by Agent '{agent.username}'. Coins credited to your wallet.",
                event_type=Notification.EventType.AGENT_PURCHASE_APPROVED,
                category=Notification.Category.WALLET,
                notification_type=Notification.NotificationType.TRANSACTION,
                data={
                    "request_id": req_id,
                    "agent_id": agent.id,
                    "agent_username": agent.username,
                    "amount": str(amount),
                    "status": "APPROVED"
                }
            )
        else:
            reason_text = reason or getattr(purchase_request, 'agent_remarks', '') or "Payment verification failed"
            return cls.create_notification(
                user=user,
                title="Coin Purchase Rejected",
                message=f"Your purchase request #{req_id} for {amount} coins was rejected by Agent '{agent.username}'. Reason: {reason_text}",
                event_type=Notification.EventType.AGENT_PURCHASE_REJECTED,
                category=Notification.Category.WALLET,
                notification_type=Notification.NotificationType.TRANSACTION,
                data={
                    "request_id": req_id,
                    "agent_id": agent.id,
                    "agent_username": agent.username,
                    "amount": str(amount),
                    "reason": reason_text,
                    "status": "REJECTED"
                }
            )

    @classmethod
    def notify_user_coin_selling_request(cls, selling_request) -> tuple[Notification, Notification]:
        """
        Event: User coin selling request.
        Notifies the managing agent and user that coins have been reserved and are pending payout review.
        """
        user = selling_request.user
        agent = selling_request.agent
        amount = selling_request.amount
        req_id = getattr(selling_request, 'request_id', selling_request.id)

        # Notify Agent
        n_agent = cls.create_notification(
            user=agent,
            title="New User Coin Selling Request",
            message=f"Player '{user.username}' requested to sell {amount} coins. Request #{req_id}. Reserved in player wallet.",
            event_type=Notification.EventType.USER_COIN_SELLING_REQUEST,
            category=Notification.Category.WALLET,
            notification_type=Notification.NotificationType.TRANSACTION,
            data={
                "request_id": req_id,
                "user_id": user.id,
                "username": user.username,
                "amount": str(amount)
            }
        )

        # Acknowledge User
        n_user = cls.create_notification(
            user=user,
            title="Coin Selling Request Submitted",
            message=f"Your request #{req_id} to sell {amount} coins has been submitted. Coins are reserved pending agent payout.",
            event_type=Notification.EventType.USER_COIN_SELLING_REQUEST,
            category=Notification.Category.WALLET,
            notification_type=Notification.NotificationType.TRANSACTION,
            data={
                "request_id": req_id,
                "agent_id": agent.id,
                "amount": str(amount)
            }
        )

        return n_agent, n_user

    @classmethod
    def notify_agent_selling_decision(
        cls,
        selling_request,
        approved: bool,
        agent_user: User = None,
        payment_reference: str = "",
        reason: str = ""
    ) -> Notification:
        """
        Event: Agent selling approval or rejection.
        Notifies user of completed external fiat payment or rejection with released reserve.
        """
        user = selling_request.user
        agent = agent_user or selling_request.agent
        amount = selling_request.amount
        req_id = getattr(selling_request, 'request_id', selling_request.id)

        if approved:
            return cls.create_notification(
                user=user,
                title="Coin Selling Request Approved",
                message=f"Your selling request #{req_id} for {amount} coins has been approved by Agent '{agent.username}'. External Ref: {payment_reference or 'Completed'}.",
                event_type=Notification.EventType.AGENT_SELLING_APPROVED,
                category=Notification.Category.WALLET,
                notification_type=Notification.NotificationType.TRANSACTION,
                data={
                    "request_id": req_id,
                    "agent_id": agent.id,
                    "amount": str(amount),
                    "payment_reference": payment_reference,
                    "status": "APPROVED"
                }
            )
        else:
            reason_text = reason or getattr(selling_request, 'rejection_reason', '') or "Selling request declined by agent"
            return cls.create_notification(
                user=user,
                title="Coin Selling Request Rejected",
                message=f"Your selling request #{req_id} for {amount} coins was rejected by Agent '{agent.username}'. Reserved coins have been unlocked back to your available balance.",
                event_type=Notification.EventType.AGENT_SELLING_REJECTED,
                category=Notification.Category.WALLET,
                notification_type=Notification.NotificationType.TRANSACTION,
                data={
                    "request_id": req_id,
                    "agent_id": agent.id,
                    "amount": str(amount),
                    "reason": reason_text,
                    "status": "REJECTED"
                }
            )

    @classmethod
    def notify_agent_coin_purchase_request(cls, agent_purchase_request) -> tuple[list[Notification], Notification]:
        """
        Event: Agent coin purchase request.
        Notifies platform administrators and acknowledges the agent.
        """
        agent = agent_purchase_request.agent
        amount = agent_purchase_request.amount
        req_id = getattr(agent_purchase_request, 'request_id', agent_purchase_request.id)

        # Notify Administrators
        admin_notifications = cls.notify_admins(
            title="New Agent Coin Purchase Request",
            message=f"Agent '{agent.username}' requested {amount} coins from platform escrow. Request #{req_id}.",
            event_type=Notification.EventType.AGENT_COIN_PURCHASE_REQUEST,
            category=Notification.Category.WALLET,
            notification_type=Notification.NotificationType.TRANSACTION,
            data={
                "request_id": req_id,
                "agent_id": agent.id,
                "agent_username": agent.username,
                "amount": str(amount)
            }
        )

        # Acknowledge Agent
        agent_notification = cls.create_notification(
            user=agent,
            title="Agent Coin Purchase Request Submitted",
            message=f"Your request #{req_id} for {amount} coins was submitted to administrators.",
            event_type=Notification.EventType.AGENT_COIN_PURCHASE_REQUEST,
            category=Notification.Category.WALLET,
            notification_type=Notification.NotificationType.TRANSACTION,
            data={"request_id": req_id, "amount": str(amount)}
        )

        return admin_notifications, agent_notification

    @classmethod
    def notify_admin_coin_allocation(
        cls,
        target_user: User,
        amount: Decimal,
        allocated_by: User = None,
        description: str = ""
    ) -> Notification:
        """
        Event: Admin coin allocation.
        Notifies target user/agent that administrator directly allocated coins to their wallet.
        """
        allocator_name = allocated_by.username if allocated_by else "Platform Administrator"
        return cls.create_notification(
            user=target_user,
            title="Admin Coin Allocation",
            message=f"{amount} coins have been directly allocated to your wallet by {allocator_name}. {description}".strip(),
            event_type=Notification.EventType.ADMIN_COIN_ALLOCATION,
            category=Notification.Category.WALLET,
            notification_type=Notification.NotificationType.TRANSACTION,
            data={
                "amount": str(amount),
                "allocated_by": allocator_name,
                "description": description
            }
        )

    @classmethod
    def notify_game_start(cls, session, participants: list = None) -> list[Notification]:
        """
        Event: Game start.
        Notifies all participating players that their game session has started.
        """
        if participants is None:
            participants = list(session.participants.select_related('user').filter(is_bot=False))

        room_name = getattr(session, 'room_display_name', 'Game Room')
        notifications = []
        for p in participants:
            if p.user:
                n = cls.create_notification(
                    user=p.user,
                    title="Game Started",
                    message=f"Game session {session.session_code} has started in {room_name}! You are seated at Seat #{p.seat_number}.",
                    event_type=Notification.EventType.GAME_START,
                    category=Notification.Category.GAME,
                    notification_type=Notification.NotificationType.GAME,
                    data={
                        "session_code": session.session_code,
                        "session_id": session.id,
                        "seat_number": p.seat_number,
                        "entry_coins": str(p.entry_coins)
                    }
                )
                notifications.append(n)
        return notifications

    @classmethod
    def notify_game_win(cls, user: User, net_payout: Decimal, session_code: str) -> Notification:
        """
        Event: Game win.
        Notifies winning player with victory confirmation and net coin credit.
        """
        return cls.create_notification(
            user=user,
            title="Victory! You Won!",
            message=f"Congratulations! You won session {session_code}! A net payout of {net_payout} coins has been credited to your wallet.",
            event_type=Notification.EventType.GAME_WIN,
            category=Notification.Category.GAME,
            notification_type=Notification.NotificationType.GAME,
            data={
                "session_code": session_code,
                "net_payout": str(net_payout),
                "is_winner": True
            }
        )

    @classmethod
    def notify_game_loss(cls, user: User, stake_lost: Decimal, session_code: str) -> Notification:
        """
        Event: Game loss.
        Notifies losing player that session completed.
        """
        return cls.create_notification(
            user=user,
            title="Match Finished",
            message=f"Game session {session_code} has finished. Better luck in your next match!",
            event_type=Notification.EventType.GAME_LOSS,
            category=Notification.Category.GAME,
            notification_type=Notification.NotificationType.GAME,
            data={
                "session_code": session_code,
                "stake_lost": str(stake_lost),
                "is_winner": False
            }
        )

    @classmethod
    def notify_game_cancellation(cls, session, reason: str = "") -> list[Notification]:
        """
        Event: Game cancellation.
        Notifies all participants that session was cancelled and entry stakes 100% refunded.
        """
        participants = session.participants.select_related('user').filter(is_bot=False)
        notifications = []
        for p in participants:
            if p.user:
                n = cls.create_notification(
                    user=p.user,
                    title="Session Cancelled & Refunded",
                    message=f"Game session {session.session_code} was cancelled ({reason or 'system reset'}). Your entry stake of {p.entry_coins} coins has been refunded to your wallet.",
                    event_type=Notification.EventType.GAME_CANCEL,
                    category=Notification.Category.GAME,
                    notification_type=Notification.NotificationType.GAME,
                    data={
                        "session_code": session.session_code,
                        "refund_amount": str(p.entry_coins),
                        "reason": reason
                    }
                )
                notifications.append(n)
        return notifications

    # -------------------------------------------------------------------------
    # Notification Query & State APIs (Requirements 3, 4, 5, 6)
    # -------------------------------------------------------------------------

    @classmethod
    def get_user_notifications(
        cls,
        user: User,
        is_read: bool = None,
        event_type: str = None,
        category: str = None
    ) -> QuerySet:
        """
        Requirement 3: List notifications for the authenticated user with optional filtering.
        Strictly user-scoped (Requirement 9).
        """
        qs = Notification.objects.filter(user=user)
        if is_read is not None:
            qs = qs.filter(is_read=is_read)
        if event_type:
            qs = qs.filter(event_type=str(event_type).upper())
        if category:
            qs = qs.filter(category=str(category).upper())
        return qs

    @classmethod
    def get_unread_count(cls, user: User) -> int:
        """
        Requirement 4: Count unread notifications for the authenticated user.
        """
        return Notification.objects.filter(user=user, is_read=False).count()

    @classmethod
    def mark_as_read(cls, notification_id: int, user: User) -> Notification:
        """
        Requirement 5: Marks a specific notification as read.
        Ensures users can only mark their own notifications (Requirement 9).
        """
        try:
            notification = Notification.objects.get(id=notification_id)
        except Notification.DoesNotExist:
            raise ObjectDoesNotExist(f"Notification with ID {notification_id} does not exist.")

        if notification.user_id != user.id and not user.is_staff:
            raise PermissionDenied("You do not have permission to modify another user's notification.")

        notification.mark_as_read()
        return notification

    @classmethod
    def mark_all_as_read(cls, user: User) -> int:
        """
        Requirement 6: Marks all unread notifications for user as read.
        Returns the number of notifications marked.
        """
        now = timezone.now()
        count = Notification.objects.filter(
            user=user,
            is_read=False
        ).update(is_read=True, read_at=now)
        return count

    @classmethod
    def delete_notification(cls, notification_id: int, user: User) -> bool:
        """
        Deletes a single notification belonging to user.
        """
        try:
            notification = Notification.objects.get(id=notification_id)
        except Notification.DoesNotExist:
            raise ObjectDoesNotExist(f"Notification with ID {notification_id} does not exist.")

        if notification.user_id != user.id and not user.is_staff:
            raise PermissionDenied("You cannot delete another user's notification.")

        notification.delete()
        return True

    @classmethod
    def clear_read_notifications(cls, user: User) -> int:
        """
        Deletes all read notifications for user.
        """
        deleted_count, _ = Notification.objects.filter(user=user, is_read=True).delete()
        return deleted_count

    # -------------------------------------------------------------------------
    # Internal Inference Helpers (Backward Compatibility)
    # -------------------------------------------------------------------------

    @classmethod
    def _infer_event_type(cls, title: str, message: str, notification_type: str) -> str:
        t = (title + " " + message).lower()

        if "registration" in t or "welcome" in t:
            return Notification.EventType.REGISTRATION_SUCCESS
        if "purchase approved" in t or "purchase request approved" in t:
            return Notification.EventType.AGENT_PURCHASE_APPROVED
        if "purchase rejected" in t:
            return Notification.EventType.AGENT_PURCHASE_REJECTED
        if "agent coin purchase request" in t or "agent coin request" in t:
            return Notification.EventType.AGENT_COIN_PURCHASE_REQUEST
        if "purchase request" in t:
            return Notification.EventType.USER_COIN_PURCHASE_REQUEST
        if "selling request approved" in t or "selling approved" in t:
            return Notification.EventType.AGENT_SELLING_APPROVED
        if "selling request rejected" in t or "selling rejected" in t:
            return Notification.EventType.AGENT_SELLING_REJECTED
        if "selling request" in t:
            return Notification.EventType.USER_COIN_SELLING_REQUEST
        if "allocated" in t or "admin coin allocation" in t:
            return Notification.EventType.ADMIN_COIN_ALLOCATION
        if "game start" in t or "session started" in t or "game session" in t and "started" in t:
            return Notification.EventType.GAME_START
        if "victory" in t or "you won" in t or "split pot" in t:
            return Notification.EventType.GAME_WIN
        if "match finished" in t or "better luck" in t:
            return Notification.EventType.GAME_LOSS
        if "refunded" in t or "cancelled" in t:
            return Notification.EventType.GAME_CANCEL

        if notification_type == Notification.NotificationType.TRANSACTION:
            return Notification.EventType.USER_COIN_PURCHASE_REQUEST
        if notification_type == Notification.NotificationType.GAME:
            return Notification.EventType.GAME_START

        return Notification.EventType.SYSTEM

    @classmethod
    def _infer_category(cls, event_type: str, notification_type: str) -> str:
        if event_type == Notification.EventType.REGISTRATION_SUCCESS:
            return Notification.Category.ACCOUNT
        if event_type in [
            Notification.EventType.USER_COIN_PURCHASE_REQUEST,
            Notification.EventType.AGENT_PURCHASE_APPROVED,
            Notification.EventType.AGENT_PURCHASE_REJECTED,
            Notification.EventType.USER_COIN_SELLING_REQUEST,
            Notification.EventType.AGENT_SELLING_APPROVED,
            Notification.EventType.AGENT_SELLING_REJECTED,
            Notification.EventType.AGENT_COIN_PURCHASE_REQUEST,
            Notification.EventType.ADMIN_COIN_ALLOCATION,
        ]:
            return Notification.Category.WALLET
        if event_type in [
            Notification.EventType.GAME_START,
            Notification.EventType.GAME_WIN,
            Notification.EventType.GAME_LOSS,
            Notification.EventType.GAME_CANCEL,
        ]:
            return Notification.Category.GAME
        return Notification.Category.SYSTEM
