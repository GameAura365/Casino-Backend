"""
Serializers for Wallet Management, Balance Operations, and Auditable Ledger.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from rest_framework import serializers
from .models import Wallet, WalletTransaction, CoinPurchaseRequest, CoinSellingRequest

User = get_user_model()


class WalletBalanceSerializer(serializers.ModelSerializer):
    """
    2. Get wallet balance API serializer.
    """
    total_balance = serializers.DecimalField(max_digits=15, decimal_places=2, read_only=True)
    owner_username = serializers.CharField(source='user.username', read_only=True)
    owner_role = serializers.CharField(source='user.role', read_only=True)

    class Meta:
        model = Wallet
        fields = (
            'id',
            'owner_username',
            'owner_role',
            'available_coins',
            'locked_coins',
            'total_balance',
            'is_locked',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields


class CreditCoinsSerializer(serializers.Serializer):
    """
    3. Credit coins API serializer.
    """
    user_id = serializers.IntegerField(
        required=False,
        help_text="Target user ID to credit (Admin can credit any user; Agent can credit their downline players. Omit for self-credit if admin)."
    )
    amount = serializers.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=True,
        min_value=Decimal('0.01'),
        help_text="Coins amount to credit (must be > 0.00)"
    )
    category = serializers.ChoiceField(
        choices=WalletTransaction.Category.choices,
        default=WalletTransaction.Category.DEPOSIT,
        required=False
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    reference_id = serializers.CharField(max_length=100, required=False, allow_blank=True)


class DebitCoinsSerializer(serializers.Serializer):
    """
    4. Debit coins API serializer.
    """
    user_id = serializers.IntegerField(
        required=False,
        help_text="Target user ID to debit (Admin can debit any user; Agent can debit downline. Omit for self-debit)."
    )
    amount = serializers.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=True,
        min_value=Decimal('0.01'),
        help_text="Coins amount to debit (must be > 0.00 and <= available_coins)"
    )
    category = serializers.ChoiceField(
        choices=WalletTransaction.Category.choices,
        default=WalletTransaction.Category.WITHDRAWAL,
        required=False
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    reference_id = serializers.CharField(max_length=100, required=False, allow_blank=True)


class LockCoinsSerializer(serializers.Serializer):
    """
    5. Lock coins API serializer.
    """
    user_id = serializers.IntegerField(
        required=False,
        help_text="Target user ID (Admin/Game Engine can lock for specific user. Defaults to authenticated user)."
    )
    amount = serializers.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=True,
        min_value=Decimal('0.01'),
        help_text="Coins to move from available to locked"
    )
    category = serializers.ChoiceField(
        choices=WalletTransaction.Category.choices,
        default=WalletTransaction.Category.GAME_BET,
        required=False
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    reference_id = serializers.CharField(max_length=100, required=False, allow_blank=True)


class UnlockCoinsSerializer(serializers.Serializer):
    """
    6. Unlock coins API serializer.
    """
    user_id = serializers.IntegerField(
        required=False,
        help_text="Target user ID (Admin/Game Engine can unlock for specific user. Defaults to authenticated user)."
    )
    amount = serializers.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=True,
        min_value=Decimal('0.01'),
        help_text="Coins to move from locked back to available"
    )
    category = serializers.ChoiceField(
        choices=WalletTransaction.Category.choices,
        default=WalletTransaction.Category.REFUND,
        required=False
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    reference_id = serializers.CharField(max_length=100, required=False, allow_blank=True)


class TransferCoinsSerializer(serializers.Serializer):
    """
    Coin Transfer Serializer (e.g. Agent to User or User to User).
    """
    receiver_identifier = serializers.CharField(
        required=True,
        help_text="Receiver username, email, or phone number"
    )
    amount = serializers.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=True,
        min_value=Decimal('0.01')
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)


class WalletTransactionLedgerSerializer(serializers.ModelSerializer):
    """
    9. Complete wallet transaction history serializer.
    """
    performed_by_username = serializers.CharField(source='performed_by.username', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)

    class Meta:
        model = WalletTransaction
        fields = (
            'id',
            'tx_id',
            'username',
            'transaction_type',
            'category',
            'amount',
            'available_balance_before',
            'available_balance_after',
            'locked_balance_before',
            'locked_balance_after',
            'reference_id',
            'description',
            'performed_by_username',
            'created_at',
        )
        read_only_fields = fields


# ============================================================================
# User Coin Purchase Module Serializers (Player -> Assigned Agent Flow)
# ============================================================================

class UserCoinPurchaseRequestCreateSerializer(serializers.Serializer):
    """
    Business flow 1, 2, 3:
    Player selects assigned agent (optional if registered under one),
    enters coins amount, payment mode, and reference.
    """
    agent_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="Target agent user ID (must be the player's assigned agent or newly chosen agent if none assigned)"
    )
    amount = serializers.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=True,
        min_value=Decimal('1.00'),
        help_text="Coins amount to purchase (must be >= 1.00)"
    )
    payment_mode = serializers.CharField(
        max_length=50,
        required=False,
        default="UPI",
        help_text="Payment method used (e.g. UPI, BANK_TRANSFER, CASH, GPAY, PHONEPE)"
    )
    payment_reference = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        help_text="Payment reference, UTR, or Transaction ID"
    )
    user_notes = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        help_text="Optional message or transaction description for the agent"
    )


class CoinPurchaseRequestListSerializer(serializers.ModelSerializer):
    """
    Compact list representation of user coin purchase requests.
    """
    player_username = serializers.CharField(source='user.username', read_only=True)
    player_phone = serializers.CharField(source='user.phone', read_only=True)
    agent_username = serializers.CharField(source='agent.username', read_only=True)
    agent_code = serializers.CharField(source='agent.agent_profile.agent_code', read_only=True, default='')

    class Meta:
        model = CoinPurchaseRequest
        fields = (
            'id',
            'request_id',
            'player_username',
            'player_phone',
            'agent_username',
            'agent_code',
            'amount',
            'status',
            'payment_mode',
            'payment_reference',
            'verified_at',
            'created_at',
        )
        read_only_fields = fields


class CoinPurchaseRequestDetailSerializer(serializers.ModelSerializer):
    """
    Comprehensive details of an individual coin purchase request.
    Includes player profile, agent info, payment verification details,
    wallet snapshot, and audit remarks.
    """
    player_id = serializers.IntegerField(source='user.id', read_only=True)
    player_username = serializers.CharField(source='user.username', read_only=True)
    player_email = serializers.CharField(source='user.email', read_only=True)
    player_phone = serializers.CharField(source='user.phone', read_only=True)

    agent_id = serializers.IntegerField(source='agent.id', read_only=True)
    agent_username = serializers.CharField(source='agent.username', read_only=True)
    agent_phone = serializers.CharField(source='agent.phone', read_only=True)
    agent_code = serializers.CharField(source='agent.agent_profile.agent_code', read_only=True, default='')

    player_wallet = serializers.SerializerMethodField()
    agent_wallet = serializers.SerializerMethodField()

    class Meta:
        model = CoinPurchaseRequest
        fields = (
            'id',
            'request_id',
            'player_id',
            'player_username',
            'player_email',
            'player_phone',
            'agent_id',
            'agent_username',
            'agent_phone',
            'agent_code',
            'amount',
            'status',
            'payment_mode',
            'payment_reference',
            'payment_proof',
            'user_notes',
            'agent_remarks',
            'verified_at',
            'player_wallet',
            'agent_wallet',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields

    def get_player_wallet(self, obj):
        if hasattr(obj.user, 'wallet'):
            w = obj.user.wallet
            return {
                'available_coins': str(w.available_coins),
                'locked_coins': str(w.locked_coins),
                'total_balance': str(w.total_balance),
            }
        return None

    def get_agent_wallet(self, obj):
        if hasattr(obj.agent, 'wallet'):
            w = obj.agent.wallet
            return {
                'available_coins': str(w.available_coins),
                'locked_coins': str(w.locked_coins),
                'total_balance': str(w.total_balance),
            }
        return None


class AgentApprovePurchaseRequestSerializer(serializers.Serializer):
    """
    Business flow 7: Agent approves request with optional verification remarks.
    """
    agent_remarks = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Optional remarks or confirmation notes on approving payment"
    )


class AgentRejectPurchaseRequestSerializer(serializers.Serializer):
    """
    Business flow 7: Agent rejects request with mandatory rejection reason.
    """
    agent_remarks = serializers.CharField(
        max_length=500,
        required=True,
        min_length=3,
        help_text="Mandatory reason for rejection (e.g. UTR not found, invalid amount)"
    )


# ============================================================================
# User Coin Selling Module Serializers (Player -> Assigned Agent Flow)
# ============================================================================

class UserCoinSellingRequestCreateSerializer(serializers.Serializer):
    """
    Business flow 1, 2, 3:
    Player enters coins to sell, payout mode, and destination account details.
    """
    amount = serializers.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=True,
        min_value=Decimal('1.00'),
        help_text="Number of coins the player wishes to redeem/sell (must be >= 1.00)"
    )
    agent_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="Target agent user ID (defaults to the player's assigned agent)"
    )
    payout_mode = serializers.CharField(
        max_length=50,
        required=False,
        default="UPI",
        help_text="Payout destination method (e.g. UPI, BANK_TRANSFER, CASH, OTHER)"
    )
    account_holder_name = serializers.CharField(
        max_length=120,
        required=False,
        allow_blank=True,
        help_text="Account holder or beneficiary name"
    )
    account_number = serializers.CharField(
        max_length=64,
        required=False,
        allow_blank=True,
        help_text="Bank account number or phone number"
    )
    ifsc_code = serializers.CharField(
        max_length=32,
        required=False,
        allow_blank=True,
        help_text="Bank IFSC code"
    )
    bank_name = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        help_text="Bank name"
    )
    upi_id = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        help_text="Player UPI ID (e.g. player@upi)"
    )
    user_notes = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        help_text="Optional remarks from the player"
    )


class CoinSellingRequestListSerializer(serializers.ModelSerializer):
    """
    Compact list representation of coin selling requests.
    """
    player_username = serializers.CharField(source='user.username', read_only=True)
    player_phone = serializers.CharField(source='user.phone', read_only=True)
    agent_username = serializers.CharField(source='agent.username', read_only=True)
    agent_code = serializers.CharField(source='agent.agent_profile.agent_code', read_only=True, default='')

    class Meta:
        model = CoinSellingRequest
        fields = (
            'id',
            'request_id',
            'player_username',
            'player_phone',
            'agent_username',
            'agent_code',
            'amount',
            'status',
            'payout_mode',
            'payment_reference',
            'approved_at',
            'payment_confirmed_at',
            'created_at',
        )
        read_only_fields = fields


class CoinSellingRequestDetailSerializer(serializers.ModelSerializer):
    """
    Detailed representation of a coin selling request.
    Includes user details, agent details, payout destination, and payment audit fields.
    """
    player_username = serializers.CharField(source='user.username', read_only=True)
    player_email = serializers.CharField(source='user.email', read_only=True)
    player_phone = serializers.CharField(source='user.phone', read_only=True)
    agent_username = serializers.CharField(source='agent.username', read_only=True)
    agent_code = serializers.CharField(source='agent.agent_profile.agent_code', read_only=True, default='')
    user_wallet = serializers.SerializerMethodField()
    agent_wallet = serializers.SerializerMethodField()

    class Meta:
        model = CoinSellingRequest
        fields = (
            'id',
            'request_id',
            'user',
            'player_username',
            'player_email',
            'player_phone',
            'agent',
            'agent_username',
            'agent_code',
            'amount',
            'status',
            'payout_mode',
            'account_holder_name',
            'account_number',
            'ifsc_code',
            'bank_name',
            'upi_id',
            'user_notes',
            'payment_mode',
            'payment_reference',
            'payment_proof',
            'agent_remarks',
            'approved_at',
            'payment_confirmed_at',
            'rejected_at',
            'created_at',
            'updated_at',
            'user_wallet',
            'agent_wallet',
        )
        read_only_fields = fields

    def get_user_wallet(self, obj):
        if hasattr(obj.user, 'wallet'):
            w = obj.user.wallet
            return {
                'available_coins': str(w.available_coins),
                'locked_coins': str(w.locked_coins),
                'total_balance': str(w.total_balance),
            }
        return None

    def get_agent_wallet(self, obj):
        if hasattr(obj.agent, 'wallet'):
            w = obj.agent.wallet
            return {
                'available_coins': str(w.available_coins),
                'locked_coins': str(w.locked_coins),
                'total_balance': str(w.total_balance),
            }
        return None


class AgentApproveSellingRequestSerializer(serializers.Serializer):
    """
    Agent approves selling request:
    Transfers coins to agent's wallet.
    Optional payment_reference if agent has already sent the fiat payment.
    """
    payment_reference = serializers.CharField(
        max_length=128,
        required=False,
        allow_blank=True,
        help_text="Optional payment UTR/reference if payment was completed immediately"
    )
    payment_mode = serializers.CharField(
        max_length=50,
        required=False,
        allow_blank=True,
        help_text="Optional payment mode used by agent (e.g. UPI, IMPS, CASH)"
    )
    agent_remarks = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Optional approval / payment remarks"
    )


class AgentConfirmPaymentSellingRequestSerializer(serializers.Serializer):
    """
    8. Agent records external payment reference and payment confirmation.
    Transitions status to PAYMENT_COMPLETED.
    """
    payment_reference = serializers.CharField(
        max_length=128,
        required=True,
        help_text="Payment reference / UTR number confirming payment to player"
    )
    payment_mode = serializers.CharField(
        max_length=50,
        required=False,
        allow_blank=True,
        help_text="Payment mode used (e.g. UPI, BANK_TRANSFER, CASH)"
    )
    agent_remarks = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Optional confirmation notes"
    )


class AgentRejectSellingRequestSerializer(serializers.Serializer):
    """
    6 & 10. Agent rejects selling request:
    Reserved coins are released back to user available balance.
    """
    agent_remarks = serializers.CharField(
        max_length=500,
        required=True,
        min_length=3,
        help_text="Mandatory reason for rejection (e.g. invalid bank details, daily limit exceeded)"
    )


class UserCancelSellingRequestSerializer(serializers.Serializer):
    """
    Player cancels their pending selling request.
    """
    cancel_reason = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Optional reason for cancellation"
    )

