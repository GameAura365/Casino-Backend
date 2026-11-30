"""
Wallet Service Layer: High-Performance, Atomic & Concurrency-Safe Coin Operations.
Uses transaction.atomic() and select_for_update() to prevent race conditions.
Maintains an immutable double-entry ledger.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from .models import Wallet, WalletTransaction, CoinPurchaseRequest, CoinSellingRequest
from apps.accounts.models import UserProfile
from apps.notifications.models import Notification
from apps.notifications.services import NotificationService

User = get_user_model()


class InsufficientBalanceException(ValidationError):
    """Raised when an operation requests more coins than available."""
    pass


class WalletFrozenException(ValidationError):
    """Raised when a wallet is frozen for security reasons."""
    pass


def _resolve_request(model, request_id, *, lock=False, related=()):
    """
    Resolve a coin request from either its numeric primary key or its public
    ``request_id`` string. URL routes accept both, so callers must never pass
    a raw string into an ``id=`` filter (that raises ValueError -> HTTP 500).
    """
    req_str = str(request_id).strip()
    qs = model.objects.all()
    if related:
        qs = qs.select_related(*related)
    if lock:
        qs = qs.select_for_update()

    if req_str.isdigit():
        match = qs.filter(id=int(req_str)).first()
        if match is not None:
            return match
    return qs.filter(request_id__iexact=req_str).first()


def get_purchase_request(request_id, *, lock=False, related=()):
    """Safe resolver for CoinPurchaseRequest (numeric id or public request_id)."""
    return _resolve_request(CoinPurchaseRequest, request_id, lock=lock, related=related)


def get_selling_request(request_id, *, lock=False, related=()):
    """Safe resolver for CoinSellingRequest (numeric id or public request_id)."""
    return _resolve_request(CoinSellingRequest, request_id, lock=lock, related=related)


def _assert_agent_can_process(request_obj, agent_user: User, action: str = "process") -> None:
    """
    An agent may only mutate a request when BOTH conditions hold:
      1. the request is assigned to that agent, and
      2. the player's current downline profile points at that agent.
    Admins are exempt. Callers must already hold the request row lock inside
    an atomic transaction.
    """
    if agent_user.is_admin_role:
        return

    profile = UserProfile.objects.select_for_update().filter(user_id=request_obj.user_id).first()

    # Bind a previously unassigned downline profile to its assigned agent.
    if profile is not None and profile.agent_id is None and request_obj.agent_id == agent_user.id:
        profile.agent = agent_user
        profile.save(update_fields=['agent'])

    profile_agent_id = profile.agent_id if profile is not None else None
    if request_obj.agent_id != agent_user.id or (
        profile_agent_id is not None and profile_agent_id != agent_user.id
    ):
        raise PermissionDenied(
            f"Access denied. You can only {action} requests assigned to your agency."
        )


def _has_coin_reservation(request_obj) -> bool:
    """True when this request has an immutable LOCK ledger reservation."""
    return WalletTransaction.objects.filter(
        reference_id=request_obj.request_id,
        transaction_type=WalletTransaction.TransactionType.LOCK,
    ).exists()


class WalletService:
    """
    Thread-safe and concurrency-safe service for managing coin balances and ledgers.
    """

    @classmethod
    def get_or_create_wallet(cls, user: User, lock: bool = False) -> Wallet:
        """
        Retrieves or provisions the user's wallet.
        If lock=True, acquires an exclusive row-level database lock (select_for_update).
        Must be called within an active transaction when lock=True.
        """
        if lock:
            # Ensure row exists before locking
            wallet, created = Wallet.objects.get_or_create(user=user)
            return Wallet.objects.select_for_update().get(id=wallet.id)
        wallet, _ = Wallet.objects.get_or_create(user=user)
        return wallet

    @classmethod
    @transaction.atomic
    def credit_coins(
        cls,
        user: User,
        amount: Decimal,
        category: str = WalletTransaction.Category.DEPOSIT,
        description: str = "",
        reference_id: str = "",
        performed_by: User = None
    ) -> tuple[Wallet, WalletTransaction]:
        """
        3. Credit coins API logic:
        Adds coins to available_coins.
        Records an auditable CREDIT ledger entry.
        """
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationError({"amount": "Credit amount must be greater than zero."})

        # Row-level lock to prevent race conditions
        wallet = cls.get_or_create_wallet(user, lock=True)

        if wallet.is_locked:
            raise WalletFrozenException("Wallet is currently frozen by administrator. Cannot credit coins.")

        available_before = wallet.available_coins
        locked_before = wallet.locked_coins

        # Update balance
        wallet.available_coins += amount
        wallet.save(update_fields=['available_coins', 'updated_at'])

        # Record immutable ledger entry
        tx = WalletTransaction.objects.create(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.CREDIT,
            category=category,
            amount=amount,
            available_balance_before=available_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=locked_before,
            reference_id=str(reference_id),
            description=description.strip() or f"Credit of {amount} coins",
            performed_by=performed_by or user
        )

        return wallet, tx

    @classmethod
    @transaction.atomic
    def debit_coins(
        cls,
        user: User,
        amount: Decimal,
        category: str = WalletTransaction.Category.WITHDRAWAL,
        description: str = "",
        reference_id: str = "",
        performed_by: User = None
    ) -> tuple[Wallet, WalletTransaction]:
        """
        4. Debit coins API logic:
        7. Validate insufficient balance.
        8. Prevent negative balances.
        Records an auditable DEBIT ledger entry.
        """
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationError({"amount": "Debit amount must be greater than zero."})

        wallet = cls.get_or_create_wallet(user, lock=True)

        if wallet.is_locked:
            raise WalletFrozenException("Wallet is currently frozen. Cannot debit coins.")

        # 7 & 8: Validate insufficient balance and prevent negative balances
        if wallet.available_coins < amount:
            raise InsufficientBalanceException({
                "error": "Insufficient available balance.",
                "required": str(amount),
                "available": str(wallet.available_coins)
            })

        available_before = wallet.available_coins
        locked_before = wallet.locked_coins

        # Update balance
        wallet.available_coins -= amount
        wallet.save(update_fields=['available_coins', 'updated_at'])

        # Record immutable ledger entry
        tx = WalletTransaction.objects.create(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.DEBIT,
            category=category,
            amount=amount,
            available_balance_before=available_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=locked_before,
            reference_id=str(reference_id),
            description=description.strip() or f"Debit of {amount} coins",
            performed_by=performed_by or user
        )

        return wallet, tx

    @classmethod
    @transaction.atomic
    def lock_coins(
        cls,
        user: User,
        amount: Decimal,
        category: str = WalletTransaction.Category.GAME_BET,
        description: str = "",
        reference_id: str = "",
        performed_by: User = None
    ) -> tuple[Wallet, WalletTransaction]:
        """
        5. Lock coins API logic:
        Moves coins from available_coins to locked_coins (e.g. entering game room or pending payout).
        7. Validate insufficient balance.
        """
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationError({"amount": "Lock amount must be greater than zero."})

        wallet = cls.get_or_create_wallet(user, lock=True)

        if wallet.is_locked:
            raise WalletFrozenException("Wallet is currently frozen. Cannot lock coins.")

        # Validate sufficient available coins
        if wallet.available_coins < amount:
            raise InsufficientBalanceException({
                "error": "Insufficient available balance to lock coins.",
                "required": str(amount),
                "available": str(wallet.available_coins)
            })

        available_before = wallet.available_coins
        locked_before = wallet.locked_coins

        # Move coins
        wallet.available_coins -= amount
        wallet.locked_coins += amount
        wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

        # Record ledger entry
        tx = WalletTransaction.objects.create(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.LOCK,
            category=category,
            amount=amount,
            available_balance_before=available_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=wallet.locked_coins,
            reference_id=str(reference_id),
            description=description.strip() or f"Locked {amount} coins for {category}",
            performed_by=performed_by or user
        )

        return wallet, tx

    @classmethod
    @transaction.atomic
    def unlock_coins(
        cls,
        user: User,
        amount: Decimal,
        category: str = WalletTransaction.Category.REFUND,
        description: str = "",
        reference_id: str = "",
        performed_by: User = None
    ) -> tuple[Wallet, WalletTransaction]:
        """
        6. Unlock coins API logic:
        Moves coins from locked_coins back to available_coins (e.g. game cancellation, bet refund).
        """
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationError({"amount": "Unlock amount must be greater than zero."})

        wallet = cls.get_or_create_wallet(user, lock=True)

        # Validate sufficient locked coins
        if wallet.locked_coins < amount:
            raise InsufficientBalanceException({
                "error": "Insufficient locked coins to release.",
                "requested_unlock": str(amount),
                "currently_locked": str(wallet.locked_coins)
            })

        available_before = wallet.available_coins
        locked_before = wallet.locked_coins

        # Move coins back
        wallet.locked_coins -= amount
        wallet.available_coins += amount
        wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

        # Record ledger entry
        tx = WalletTransaction.objects.create(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.UNLOCK,
            category=category,
            amount=amount,
            available_balance_before=available_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=wallet.locked_coins,
            reference_id=str(reference_id),
            description=description.strip() or f"Unlocked {amount} coins ({category})",
            performed_by=performed_by or user
        )

        return wallet, tx

    @classmethod
    @transaction.atomic
    def transfer_coins(
        cls,
        sender: User,
        receiver: User,
        amount: Decimal,
        description: str = "",
        reference_id: str = "",
        performed_by: User = None
    ) -> tuple[Wallet, Wallet, WalletTransaction, WalletTransaction]:
        """
        Transfers coins between two users (e.g. Agent to Player or Player to Player).
        Acquires row-level locks in deterministic ID order to strictly prevent deadlocks.
        """
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationError({"amount": "Transfer amount must be greater than zero."})

        if sender.id == receiver.id:
            raise ValidationError({"receiver": "Cannot transfer coins to yourself."})

        # Deadlock prevention: sort by ID
        first_id, second_id = (sender.id, receiver.id) if sender.id < receiver.id else (receiver.id, sender.id)
        first_user = sender if sender.id == first_id else receiver
        second_user = receiver if receiver.id == second_id else sender

        # Lock both wallets in deterministic order
        first_wallet = cls.get_or_create_wallet(first_user, lock=True)
        second_wallet = cls.get_or_create_wallet(second_user, lock=True)

        sender_wallet = first_wallet if sender.id == first_id else second_wallet
        receiver_wallet = second_wallet if receiver.id == second_id else first_wallet

        if sender_wallet.is_locked:
            raise WalletFrozenException("Sender wallet is frozen.")
        if receiver_wallet.is_locked:
            raise WalletFrozenException("Receiver wallet is frozen.")

        if sender_wallet.available_coins < amount:
            raise InsufficientBalanceException({
                "error": "Insufficient sender balance.",
                "required": str(amount),
                "available": str(sender_wallet.available_coins)
            })

        # 1. Debit sender
        sender_avail_before = sender_wallet.available_coins
        sender_wallet.available_coins -= amount
        sender_wallet.save(update_fields=['available_coins', 'updated_at'])

        sender_tx = WalletTransaction.objects.create(
            wallet=sender_wallet,
            user=sender,
            transaction_type=WalletTransaction.TransactionType.DEBIT,
            category=WalletTransaction.Category.AGENT_TRANSFER,
            amount=amount,
            available_balance_before=sender_avail_before,
            available_balance_after=sender_wallet.available_coins,
            locked_balance_before=sender_wallet.locked_coins,
            locked_balance_after=sender_wallet.locked_coins,
            reference_id=str(reference_id),
            description=description or f"Transfer to {receiver.username}",
            performed_by=performed_by or sender
        )

        # 2. Credit receiver
        receiver_avail_before = receiver_wallet.available_coins
        receiver_wallet.available_coins += amount
        receiver_wallet.save(update_fields=['available_coins', 'updated_at'])

        receiver_tx = WalletTransaction.objects.create(
            wallet=receiver_wallet,
            user=receiver,
            transaction_type=WalletTransaction.TransactionType.CREDIT,
            category=WalletTransaction.Category.AGENT_TRANSFER,
            amount=amount,
            available_balance_before=receiver_avail_before,
            available_balance_after=receiver_wallet.available_coins,
            locked_balance_before=receiver_wallet.locked_coins,
            locked_balance_after=receiver_wallet.locked_coins,
            reference_id=str(reference_id),
            description=description or f"Transfer from {sender.username}",
            performed_by=performed_by or sender
        )

        return sender_wallet, receiver_wallet, sender_tx, receiver_tx

    @classmethod
    @transaction.atomic
    def transfer_locked_coins(
        cls,
        sender: User,
        receiver: User,
        amount: Decimal,
        description: str = "",
        reference_id: str = "",
        performed_by: User = None
    ) -> tuple[Wallet, Wallet, WalletTransaction, WalletTransaction]:
        """
        Transfers reserved (locked) coins from sender to receiver's available coins.
        Used when an agent approves a player's coin selling request.
        - Sender: locked_coins is debited (amount subtracted from locked_coins).
        - Receiver: available_coins is credited (amount added to available_coins).
        - Row-level locks in deterministic ID order to prevent deadlocks.
        - Emits 2 immutable ledger transactions with exact balance snapshots.
        """
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationError({"amount": "Transfer amount must be greater than zero."})

        if sender.id == receiver.id:
            raise ValidationError({"receiver": "Cannot transfer coins to yourself."})

        # Deadlock prevention: sort by ID
        first_id, second_id = (sender.id, receiver.id) if sender.id < receiver.id else (receiver.id, sender.id)
        first_user = sender if sender.id == first_id else receiver
        second_user = receiver if receiver.id == second_id else sender

        first_wallet = cls.get_or_create_wallet(first_user, lock=True)
        second_wallet = cls.get_or_create_wallet(second_user, lock=True)

        sender_wallet = first_wallet if sender.id == first_id else second_wallet
        receiver_wallet = second_wallet if receiver.id == second_id else first_wallet

        if sender_wallet.is_locked:
            raise WalletFrozenException("Sender wallet is frozen.")
        if receiver_wallet.is_locked:
            raise WalletFrozenException("Receiver wallet is frozen.")

        # Ensure sender actually has enough locked coins
        if sender_wallet.locked_coins < amount:
            raise InsufficientBalanceException({
                "error": "Insufficient locked coins to complete transfer.",
                "required": str(amount),
                "locked": str(sender_wallet.locked_coins)
            })

        # 1. Deduct from sender's locked_coins
        sender_avail = sender_wallet.available_coins
        sender_locked_before = sender_wallet.locked_coins
        sender_wallet.locked_coins -= amount
        sender_wallet.save(update_fields=['locked_coins', 'updated_at'])

        sender_tx = WalletTransaction.objects.create(
            wallet=sender_wallet,
            user=sender,
            transaction_type=WalletTransaction.TransactionType.DEBIT,
            category=WalletTransaction.Category.AGENT_TRANSFER,
            amount=amount,
            available_balance_before=sender_avail,
            available_balance_after=sender_avail,
            locked_balance_before=sender_locked_before,
            locked_balance_after=sender_wallet.locked_coins,
            reference_id=str(reference_id),
            description=description or f"Coin selling settlement transferred to {receiver.username}",
            performed_by=performed_by or sender
        )

        # 2. Add to receiver's available_coins
        receiver_avail_before = receiver_wallet.available_coins
        receiver_locked = receiver_wallet.locked_coins
        receiver_wallet.available_coins += amount
        receiver_wallet.save(update_fields=['available_coins', 'updated_at'])

        receiver_tx = WalletTransaction.objects.create(
            wallet=receiver_wallet,
            user=receiver,
            transaction_type=WalletTransaction.TransactionType.CREDIT,
            category=WalletTransaction.Category.AGENT_TRANSFER,
            amount=amount,
            available_balance_before=receiver_avail_before,
            available_balance_after=receiver_wallet.available_coins,
            locked_balance_before=receiver_locked,
            locked_balance_after=receiver_locked,
            reference_id=str(reference_id),
            description=description or f"Acquired {amount} coins from Player {sender.username}",
            performed_by=performed_by or receiver
        )

        return sender_wallet, receiver_wallet, sender_tx, receiver_tx



# ============================================================================
# User Coin Purchase Service (Player -> Assigned Agent Purchase Flow)
# ============================================================================

class UserCoinPurchaseService:
    """
    Business logic service for User Coin Purchase Requests:
    1. User selects their assigned agent & enters coins required.
    2. User submits purchase request with payment verification details.
    3. Assigned agent receives an in-app notification.
    4. Agent views pending requests.
    5. Agent manually verifies payment.
    6. Agent approves or rejects request.
    7. On approval: coins deducted from agent wallet & credited to player wallet atomically.
    8. Duplicate approvals strictly prevented with row-level locks.
    9. On rejection: no coins deducted or credited; reason stored.
    10. Player receives an in-app notification.
    11. Both wallets' audit ledger histories are updated.
    """

    @classmethod
    @transaction.atomic
    def submit_purchase_request(cls, user: User, data: dict) -> CoinPurchaseRequest:
        """
        Business flow 1, 2, 3:
        User selects assigned agent, enters coins and payment reference, submits request.
        Business flow 4:
        Agent receives in-app notification.
        """
        if user.role != User.Role.USER:
            raise PermissionDenied("Only registered players can submit coin purchase requests to agents.")

        raw_amount = data.get('amount')
        try:
            amount = Decimal(str(raw_amount))
        except (ValueError, TypeError):
            raise ValidationError({"amount": "Invalid coin amount provided."})

        if amount <= Decimal('0.00'):
            raise ValidationError({"amount": "Coin amount must be greater than zero."})

        # 1. Resolve Assigned Agent
        user_profile = UserProfile.objects.filter(user=user).select_related('agent').first()
        target_agent_id = data.get('agent_id')

        if user_profile and user_profile.agent:
            assigned_agent = user_profile.agent
            if target_agent_id and int(target_agent_id) != assigned_agent.id:
                raise ValidationError({
                    "agent_id": f"You are assigned to Agent '{assigned_agent.username}'. You can only request coins from your assigned agent."
                })
            agent = assigned_agent
        else:
            if not target_agent_id:
                # Fallback to default active agent so player is not blocked
                default_agent = User.objects.filter(role=User.Role.AGENT, is_active=True).first()
                if default_agent:
                    agent = default_agent
                else:
                    raise ValidationError({"agent_id": "You must select an agent for your coin purchase request."})
            else:
                agent = get_object_or_404(User, id=target_agent_id, role=User.Role.AGENT)
            if user_profile:
                user_profile.agent = agent
                user_profile.save(update_fields=['agent'])
            else:
                user_profile = UserProfile.objects.create(user=user, agent=agent)

        # Validate agent account is active
        agent_profile = getattr(agent, 'agent_profile', None)
        if not agent.is_active or (agent_profile and not agent_profile.is_active):
            raise ValidationError({"agent_id": f"Agent '{agent.username}' is currently inactive. Contact platform support."})

        payment_mode = data.get('payment_mode', 'UPI').strip()
        payment_reference = data.get('payment_reference', '').strip()
        user_notes = data.get('user_notes', '').strip()
        payment_proof = data.get('payment_proof')

        coin_req = CoinPurchaseRequest.objects.create(
            user=user,
            agent=agent,
            amount=amount,
            payment_mode=payment_mode,
            payment_reference=payment_reference,
            payment_proof=payment_proof,
            user_notes=user_notes,
            status=CoinPurchaseRequest.Status.PENDING
        )

        # 4. Agent receives in-app notification
        agent_code = getattr(agent_profile, 'agent_code', agent.username)
        NotificationService.create_notification(
            user=agent,
            title="New User Coin Purchase Request",
            message=f"Player '{user.username}' requested {amount} coins via {payment_mode}. Ref: {payment_reference or 'N/A'}. Request ID: {coin_req.request_id}.",
            notification_type=Notification.NotificationType.TRANSACTION
        )

        # Acknowledgment to player
        NotificationService.create_notification(
            user=user,
            title="Coin Purchase Request Submitted",
            message=f"Your request {coin_req.request_id} for {amount} coins was submitted to Agent '{agent.username}' ({agent_code}). Awaiting payment verification.",
            notification_type=Notification.NotificationType.TRANSACTION
        )

        return coin_req

    @classmethod
    @transaction.atomic
    def approve_purchase_request(
        cls,
        request_id,
        agent_user: User,
        agent_remarks: str = ""
    ) -> tuple[CoinPurchaseRequest, WalletTransaction, WalletTransaction]:
        """
        Business flow 6, 7, 8:
        Agent manually verifies payment and approves request.
        - Concurrency safe: row-level lock on request entity.
        - Prevent duplicate approvals.
        - Check agent wallet balance.
        - Deduct coins from agent wallet and credit to player wallet atomically.
        - Update transaction history for both accounts.
        Business flow 9:
        Player receives in-app approval notification.
        """
        coin_req = get_purchase_request(
            request_id,
            lock=True,
            related=('user', 'agent', 'user__user_profile'),
        )
        if coin_req is None:
            raise ValidationError({"error": f"Coin purchase request with ID '{request_id}' does not exist."})

        # Both the assignment and the player's current downline must match.
        _assert_agent_can_process(coin_req, agent_user, action="process")

        # Prevent duplicate approvals / processing
        if coin_req.status != CoinPurchaseRequest.Status.PENDING:
            processed_time = coin_req.verified_at.strftime("%Y-%m-%d %H:%M:%S") if coin_req.verified_at else ""
            raise ValidationError({
                "status": f"Request {coin_req.request_id} cannot be approved because it has already been processed with status '{coin_req.status}' on {processed_time}."
            })

        # Check agent wallet balance
        agent_wallet = WalletService.get_or_create_wallet(coin_req.agent, lock=True)
        if agent_wallet.available_coins < coin_req.amount:
            raise InsufficientBalanceException({
                "error": f"Insufficient wallet balance. You have {agent_wallet.available_coins} coins, but this request requires {coin_req.amount} coins.",
                "available": str(agent_wallet.available_coins),
                "required": str(coin_req.amount)
            })

        # Atomic transfer: Debit agent wallet, Credit player wallet with double-entry ledgers
        sender_w, receiver_w, s_tx, r_tx = WalletService.transfer_coins(
            sender=coin_req.agent,
            receiver=coin_req.user,
            amount=coin_req.amount,
            description=f"Player Coin Purchase ({coin_req.request_id})" + (f": {agent_remarks.strip()}" if agent_remarks else ""),
            reference_id=coin_req.request_id,
            performed_by=agent_user
        )

        # Update Request entity
        coin_req.status = CoinPurchaseRequest.Status.APPROVED
        coin_req.agent_remarks = agent_remarks.strip()
        coin_req.verified_at = timezone.now()
        coin_req.save(update_fields=['status', 'agent_remarks', 'verified_at', 'updated_at'])

        # 9. User receives in-app approval notification
        NotificationService.create_notification(
            user=coin_req.user,
            title="Coin Purchase Approved",
            message=f"Congratulations! Your purchase request {coin_req.request_id} for {coin_req.amount} coins has been approved by Agent '{agent_user.username}'. {coin_req.amount} coins have been credited to your wallet.",
            notification_type=Notification.NotificationType.TRANSACTION
        )

        return coin_req, s_tx, r_tx

    @classmethod
    @transaction.atomic
    def reject_purchase_request(
        cls,
        request_id,
        agent_user: User,
        agent_remarks: str = ""
    ) -> CoinPurchaseRequest:
        """
        Business flow 6, 7:
        Agent manually verifies payment and rejects request (e.g. invalid UTR/unreceived funds).
        - No coins deducted or credited.
        Business flow 9:
        Player receives in-app rejection notification with reason.
        """
        coin_req = get_purchase_request(
            request_id,
            lock=True,
            related=('user', 'agent', 'user__user_profile'),
        )
        if coin_req is None:
            raise ValidationError({"error": f"Coin purchase request with ID '{request_id}' does not exist."})

        _assert_agent_can_process(coin_req, agent_user, action="process")

        # Prevent duplicate rejection/processing
        if coin_req.status != CoinPurchaseRequest.Status.PENDING:
            raise ValidationError({
                "status": f"Request {coin_req.request_id} cannot be rejected because it is already '{coin_req.status}'."
            })

        remarks = agent_remarks.strip() or "Payment verification failed or UTR reference not found in bank/UPI statement."

        coin_req.status = CoinPurchaseRequest.Status.REJECTED
        coin_req.agent_remarks = remarks
        coin_req.verified_at = timezone.now()
        coin_req.save(update_fields=['status', 'agent_remarks', 'verified_at', 'updated_at'])

        # 9. User receives in-app rejection notification
        NotificationService.create_notification(
            user=coin_req.user,
            title="Coin Purchase Rejected",
            message=f"Your purchase request {coin_req.request_id} for {coin_req.amount} coins was rejected by Agent '{agent_user.username}'. Reason: {remarks}",
            notification_type=Notification.NotificationType.TRANSACTION
        )

        return coin_req

    @classmethod
    @transaction.atomic
    def cancel_purchase_request(
        cls,
        request_id,
        user: User,
        cancel_reason: str = ""
    ) -> CoinPurchaseRequest:
        """
        Player cancels their own pending coin purchase request. No coins have
        been reserved for a purchase request, so no wallet mutation is needed.
        """
        coin_req = get_purchase_request(request_id, lock=True, related=('agent',))
        if coin_req is None:
            raise ValidationError({"error": f"Coin purchase request with ID '{request_id}' does not exist."})

        if coin_req.user_id != user.id and not user.is_admin_role:
            raise PermissionDenied("You can only cancel your own coin purchase requests.")

        if coin_req.status != CoinPurchaseRequest.Status.PENDING:
            raise ValidationError({
                "status": f"Request {coin_req.request_id} cannot be cancelled because it is in '{coin_req.status}' status."
            })

        coin_req.status = CoinPurchaseRequest.Status.CANCELLED
        reason = (cancel_reason or '').strip()
        if reason:
            coin_req.user_notes = (coin_req.user_notes + " | " if coin_req.user_notes else "") + f"Cancelled: {reason}"
        coin_req.verified_at = timezone.now()
        coin_req.save(update_fields=['status', 'user_notes', 'verified_at', 'updated_at'])

        NotificationService.create_notification(
            user=coin_req.user,
            title="Coin Purchase Request Cancelled",
            message=f"Your purchase request {coin_req.request_id} for {coin_req.amount} coins was cancelled."
                    + (f" Reason: {reason}" if reason else ""),
            notification_type=Notification.NotificationType.TRANSACTION
        )

        return coin_req

    @classmethod
    def get_requests_queryset(cls, user: User, status_filter: str = None, search_query: str = None):
        """
        Returns coin purchase requests according to caller role:
        - USER: Strictly their own requests.
        - AGENT: Requests submitted to them by their assigned downline users.
        - ADMIN: All platform requests.
        """
        if user.is_user_role:
            qs = CoinPurchaseRequest.objects.filter(user=user).select_related('agent', 'agent__agent_profile')
        elif user.is_agent_role:
            qs = CoinPurchaseRequest.objects.filter(
                models.Q(agent=user) | models.Q(user__user_profile__agent=user)
            ).select_related('user', 'user__user_profile').distinct()
        elif user.is_admin_role:
            qs = CoinPurchaseRequest.objects.all().select_related('user', 'agent', 'agent__agent_profile')
        else:
            raise PermissionDenied("You do not have permission to view coin purchase requests.")

        if status_filter:
            qs = qs.filter(status__iexact=status_filter.strip())

        if search_query:
            from django.db.models import Q
            q = search_query.strip()
            qs = qs.filter(
                Q(request_id__icontains=q) |
                Q(payment_reference__icontains=q) |
                Q(user__username__icontains=q) |
                Q(agent__username__icontains=q)
            )

        return qs.order_by('-created_at')


# ============================================================================
# User Coin Selling Service (Player -> Assigned Agent Selling / Cashout Flow)
# ============================================================================

class UserCoinSellingService:
    """
    Business logic service for User Coin Selling Requests:
    1. User enters number of coins to sell.
    2. User submits selling request with payout account details.
    3. Backend reserves requested coins in user's wallet (lock_coins).
    4. Agent receives an in-app notification.
    5. Agent reviews the request.
    6. Agent approves or rejects the request.
    7. On approval, reserved coins are transferred to agent wallet.
    8. Agent records external payment reference and confirmation.
    9. User receives approval and payment status notification.
    10. On rejection, reserved coins are released back to available balance.
    """

    @classmethod
    @transaction.atomic
    def submit_selling_request(cls, user: User, data: dict) -> CoinSellingRequest:
        amount = Decimal(str(data['amount']))
        if amount <= Decimal('0.00'):
            raise ValidationError({"amount": "Selling amount must be greater than zero."})

        # Find assigned agent
        agent_id = data.get('agent_id')
        user_profile = UserProfile.objects.filter(user=user).select_related('agent', 'agent__agent_profile').first()
        assigned_agent = user_profile.agent if user_profile else None

        if agent_id:
            try:
                agent = User.objects.get(id=agent_id, role=User.Role.AGENT, is_active=True)
            except User.DoesNotExist:
                raise ValidationError({"agent_id": f"Active agent with ID {agent_id} does not exist."})

            if assigned_agent and assigned_agent != agent and not user.is_admin_role:
                raise ValidationError({
                    "agent_id": f"You can only sell coins to your assigned agent '{assigned_agent.username}'."
                })
        else:
            if not assigned_agent:
                # Fallback to default active agent so player is not blocked
                default_agent = User.objects.filter(role=User.Role.AGENT, is_active=True).first()
                if default_agent:
                    agent = default_agent
                    if user_profile:
                        user_profile.agent = agent
                        user_profile.save(update_fields=['agent'])
                    else:
                        UserProfile.objects.create(user=user, agent=agent)
                else:
                    raise ValidationError({
                        "agent_id": "You must select an agent for your coin selling request, or contact support to assign an agent."
                    })
            else:
                agent = assigned_agent

        # 3. Verify and reserve the requested coins. The wallet row is locked for
        # the duration of this atomic block so two concurrent sell requests can
        # never reserve the same coins.
        user_wallet = WalletService.get_or_create_wallet(user, lock=True)
        if user_wallet.available_coins < amount:
            raise InsufficientBalanceException({
                "error": f"Insufficient available coins. You have {user_wallet.available_coins} available, but requested {amount}.",
                "available": str(user_wallet.available_coins),
                "required": str(amount)
            })

        payout_mode = data.get('payout_mode', CoinSellingRequest.PayoutMode.UPI)

        # Create the request first so the LOCK ledger can reference its public ID.
        selling_req = CoinSellingRequest.objects.create(
            user=user,
            agent=agent,
            amount=amount,
            status=CoinSellingRequest.Status.PENDING,
            payout_mode=payout_mode,
            account_holder_name=data.get('account_holder_name', ''),
            account_number=data.get('account_number', ''),
            ifsc_code=data.get('ifsc_code', ''),
            bank_name=data.get('bank_name', ''),
            upi_id=data.get('upi_id', ''),
            user_notes=data.get('user_notes', '')
        )

        # Reserve coins immediately: available -> locked, with an immutable LOCK
        # ledger entry. A failure here rolls back the whole request creation.
        WalletService.lock_coins(
            user=user,
            amount=amount,
            category=WalletTransaction.Category.WITHDRAWAL,
            description=f"Reserved for coin selling request {selling_req.request_id}",
            reference_id=selling_req.request_id,
            performed_by=user,
        )

        # 4. Agent receives notification
        agent_code = getattr(getattr(agent, 'agent_profile', None), 'agent_code', '')
        NotificationService.create_notification(
            user=agent,
            title="New Coin Selling Request",
            message=f"Player '{user.username}' submitted request {selling_req.request_id} to sell {amount} coins via {payout_mode}. Awaiting your review.",
            notification_type=Notification.NotificationType.TRANSACTION
        )

        # Acknowledgment to user
        NotificationService.create_notification(
            user=user,
            title="Coin Selling Request Submitted",
            message=f"Your request {selling_req.request_id} to sell {amount} coins was submitted to Agent '{agent.username}' ({agent_code}). {amount} coins have been reserved in your wallet pending review.",
            notification_type=Notification.NotificationType.TRANSACTION
        )

        return selling_req

    @classmethod
    @transaction.atomic
    def approve_selling_request(
        cls,
        request_id,
        agent_user: User,
        payment_reference: str = "",
        payment_mode: str = "",
        payment_proof=None,
        agent_remarks: str = ""
    ) -> tuple[CoinSellingRequest, WalletTransaction, WalletTransaction]:
        """
        Agent approves coin selling request:
        - Transfers reserved coins from user's locked balance to agent's wallet.
        - If payment_reference is provided, marks PAYMENT_COMPLETED.
        - Otherwise, marks PAYMENT_PENDING.
        - Notifies player.
        """
        selling_req = get_selling_request(
            request_id,
            lock=True,
            related=('user', 'agent', 'user__user_profile'),
        )
        if selling_req is None:
            raise ValidationError({"error": f"Coin selling request with ID '{request_id}' does not exist."})

        _assert_agent_can_process(selling_req, agent_user, action="process")

        # Prevent double processing
        if selling_req.status != CoinSellingRequest.Status.PENDING:
            raise ValidationError({
                "status": f"Request {selling_req.request_id} cannot be approved because it has already been processed with status '{selling_req.status}'."
            })

        # 7. On approval, consume the coins reserved at submission time and
        # transfer them to the agent. The legacy available-balance fallback is
        # retained only for requests created before reservations were enforced.
        user_wallet = WalletService.get_or_create_wallet(selling_req.user, lock=True)
        had_locked = _has_coin_reservation(selling_req) or user_wallet.locked_coins >= selling_req.amount
        settlement_description = f"Coin Selling Settlement ({selling_req.request_id})" + (
            f": {(agent_remarks or '').strip()}" if agent_remarks else ""
        )

        if had_locked:
            sender_w, receiver_w, s_tx, r_tx = WalletService.transfer_locked_coins(
                sender=selling_req.user,
                receiver=selling_req.agent,
                amount=selling_req.amount,
                description=settlement_description,
                reference_id=selling_req.request_id,
                performed_by=agent_user
            )
        elif user_wallet.available_coins >= selling_req.amount:
            sender_w, receiver_w, s_tx, r_tx = WalletService.transfer_coins(
                sender=selling_req.user,
                receiver=selling_req.agent,
                amount=selling_req.amount,
                description=settlement_description,
                reference_id=selling_req.request_id,
                performed_by=agent_user
            )
        else:
            raise InsufficientBalanceException({
                "error": f"Player '{selling_req.user.username}' has insufficient reserved coins ({user_wallet.locked_coins}) to fulfill this {selling_req.amount} coin sale.",
                "available": str(user_wallet.locked_coins),
                "required": str(selling_req.amount)
            })

        now = timezone.now()
        selling_req.approved_at = now
        selling_req.agent_remarks = (agent_remarks or '').strip()

        # Check if agent also provided payment confirmation right away
        payment_ref = (payment_reference or '').strip()
        if payment_ref:
            selling_req.status = CoinSellingRequest.Status.PAYMENT_COMPLETED
            selling_req.payment_reference = payment_ref
            selling_req.payment_mode = (payment_mode or '').strip() or selling_req.payout_mode
            selling_req.payment_confirmed_at = now
            if payment_proof:
                selling_req.payment_proof = payment_proof
            notification_title = "Coin Selling Approved & Payment Completed"
            notification_msg = f"Your selling request {selling_req.request_id} for {selling_req.amount} coins has been approved and paid by Agent '{agent_user.username}'. Payment Ref / UTR: {payment_ref}."
        else:
            selling_req.status = CoinSellingRequest.Status.PAYMENT_PENDING
            notification_title = "Coin Selling Approved - Payment Pending"
            notification_msg = f"Your selling request {selling_req.request_id} for {selling_req.amount} coins has been approved by Agent '{agent_user.username}'. Coins transferred. Payout is in process."

        selling_req.save()

        # 9. User receives approval and payment status notification
        NotificationService.create_notification(
            user=selling_req.user,
            title=notification_title,
            message=notification_msg,
            notification_type=Notification.NotificationType.TRANSACTION
        )

        return selling_req, s_tx, r_tx

    @classmethod
    @transaction.atomic
    def confirm_payment(
        cls,
        request_id: int,
        agent_user: User,
        payment_reference: str,
        payment_mode: str = "",
        payment_proof=None,
        agent_remarks: str = ""
    ) -> CoinSellingRequest:
        """
        8. Agent records external payment reference and payment confirmation:
        Transitions status from APPROVED or PAYMENT_PENDING to PAYMENT_COMPLETED.
        """
        selling_req = get_selling_request(
            request_id,
            lock=True,
            related=('user', 'agent', 'user__user_profile'),
        )
        if selling_req is None:
            raise ValidationError({"error": f"Coin selling request with ID {request_id} does not exist."})

        _assert_agent_can_process(selling_req, agent_user, action="confirm payment for")

        if selling_req.status == CoinSellingRequest.Status.PAYMENT_COMPLETED:
            raise ValidationError({
                "status": f"Request {selling_req.request_id} already has payment confirmed on {selling_req.payment_confirmed_at}."
            })

        if selling_req.status not in [CoinSellingRequest.Status.APPROVED, CoinSellingRequest.Status.PAYMENT_PENDING]:
            raise ValidationError({
                "status": f"Cannot confirm payment for request in '{selling_req.status}' status. It must be approved first."
            })

        ref = (payment_reference or '').strip()
        if not ref:
            raise ValidationError({"payment_reference": "Payment reference / UTR number is required."})

        selling_req.payment_reference = ref
        if (payment_mode or '').strip():
            selling_req.payment_mode = payment_mode.strip()
        if payment_proof:
            selling_req.payment_proof = payment_proof
        if (agent_remarks or '').strip():
            selling_req.agent_remarks = (selling_req.agent_remarks + " | " if selling_req.agent_remarks else "") + agent_remarks.strip()

        selling_req.payment_confirmed_at = timezone.now()
        selling_req.status = CoinSellingRequest.Status.PAYMENT_COMPLETED
        selling_req.save()

        # 9. User receives payment confirmation notification
        NotificationService.create_notification(
            user=selling_req.user,
            title="Coin Selling Payment Completed",
            message=f"Agent '{agent_user.username}' has confirmed your fiat payment for request {selling_req.request_id} ({selling_req.amount} coins). UTR / Ref: {ref}.",
            notification_type=Notification.NotificationType.TRANSACTION
        )

        return selling_req

    @classmethod
    @transaction.atomic
    def reject_selling_request(
        cls,
        request_id,
        agent_user: User,
        agent_remarks: str = ""
    ) -> CoinSellingRequest:
        """
        6 & 10: On rejection, reserved coins are released back to user's available balance.
        """
        selling_req = get_selling_request(
            request_id,
            lock=True,
            related=('user', 'agent', 'user__user_profile'),
        )
        if selling_req is None:
            raise ValidationError({"error": f"Coin selling request with ID '{request_id}' does not exist."})

        _assert_agent_can_process(selling_req, agent_user, action="reject")

        if selling_req.status != CoinSellingRequest.Status.PENDING:
            raise ValidationError({
                "status": f"Request {selling_req.request_id} cannot be rejected because it is already '{selling_req.status}'."
            })

        remarks = (agent_remarks or '').strip() or "Request rejected by agent."

        # 10. Release reserved coins back to user available balance. A LOCK
        # ledger for this request is the proof that coins were reserved.
        user_wallet = WalletService.get_or_create_wallet(selling_req.user, lock=True)
        if _has_coin_reservation(selling_req) or user_wallet.locked_coins >= selling_req.amount:
            WalletService.unlock_coins(
                user=selling_req.user,
                amount=selling_req.amount,
                category=WalletTransaction.Category.REFUND,
                description=f"Coin Selling Request {selling_req.request_id} rejected: {remarks}",
                reference_id=selling_req.request_id,
                performed_by=agent_user
            )

        selling_req.status = CoinSellingRequest.Status.REJECTED
        selling_req.agent_remarks = remarks
        selling_req.rejected_at = timezone.now()
        selling_req.save(update_fields=['status', 'agent_remarks', 'rejected_at', 'updated_at'])

        # Notify user
        NotificationService.create_notification(
            user=selling_req.user,
            title="Coin Selling Request Rejected",
            message=f"Your selling request {selling_req.request_id} for {selling_req.amount} coins was rejected by Agent '{agent_user.username}'. Reason: {remarks}. Your {selling_req.amount} reserved coins have been restored to your available balance.",
            notification_type=Notification.NotificationType.TRANSACTION
        )

        return selling_req

    @classmethod
    @transaction.atomic
    def cancel_selling_request(
        cls,
        request_id: int,
        user: User,
        cancel_reason: str = ""
    ) -> CoinSellingRequest:
        """
        Player cancels their own pending coin selling request:
        Releases reserved coins back to available balance.
        """
        selling_req = get_selling_request(request_id, lock=True, related=('agent',))
        if selling_req is None:
            raise ValidationError({"error": f"Coin selling request with ID {request_id} does not exist."})

        if selling_req.user_id != user.id and not user.is_admin_role:
            raise PermissionDenied("You can only cancel your own coin selling requests.")

        if selling_req.status != CoinSellingRequest.Status.PENDING:
            raise ValidationError({
                "status": f"Request {selling_req.request_id} cannot be cancelled because it is in '{selling_req.status}' status."
            })

        # Release the coins reserved at submission. Legacy requests that were
        # created before reservations were enforced have no LOCK ledger and
        # therefore nothing to unlock.
        user_wallet = WalletService.get_or_create_wallet(selling_req.user, lock=True)
        if _has_coin_reservation(selling_req) or user_wallet.locked_coins >= selling_req.amount:
            WalletService.unlock_coins(
                user=selling_req.user,
                amount=selling_req.amount,
                category=WalletTransaction.Category.REFUND,
                description=f"Coin Selling Request {selling_req.request_id} cancelled by player",
                reference_id=selling_req.request_id,
                performed_by=user
            )

        selling_req.status = CoinSellingRequest.Status.CANCELLED
        reason = (cancel_reason or '').strip()
        if reason:
            selling_req.user_notes = (selling_req.user_notes + " | Cancelled: " if selling_req.user_notes else "Cancelled: ") + reason
        selling_req.save(update_fields=['status', 'user_notes', 'updated_at'])

        return selling_req

    @classmethod
    def get_requests_queryset(cls, user: User, status_filter: str = None, search_query: str = None):
        if user.is_user_role:
            qs = CoinSellingRequest.objects.filter(user=user).select_related('agent', 'agent__agent_profile')
        elif user.is_agent_role:
            qs = CoinSellingRequest.objects.filter(
                models.Q(agent=user) | models.Q(user__user_profile__agent=user)
            ).select_related('user', 'user__user_profile').distinct()
        elif user.is_admin_role:
            qs = CoinSellingRequest.objects.all().select_related('user', 'agent', 'agent__agent_profile')
        else:
            raise PermissionDenied("You do not have permission to view coin selling requests.")

        if status_filter:
            qs = qs.filter(status__iexact=status_filter.strip())

        if search_query:
            from django.db.models import Q
            q = search_query.strip()
            qs = qs.filter(
                Q(request_id__icontains=q) |
                Q(payment_reference__icontains=q) |
                Q(upi_id__icontains=q) |
                Q(account_number__icontains=q) |
                Q(user__username__icontains=q) |
                Q(agent__username__icontains=q)
            )

        return qs.order_by('-created_at')


