"""
Views for Wallet Management, Balance Operations, and Ledger History.
Enforces role-based permissions, concurrency locks, and audit tracking.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import Wallet, WalletTransaction, CoinPurchaseRequest, CoinSellingRequest
from .services import (
    WalletService,
    UserCoinPurchaseService,
    UserCoinSellingService,
    get_purchase_request,
    get_selling_request,
    InsufficientBalanceException,
    WalletFrozenException,
)
from .serializers import (
    WalletBalanceSerializer,
    CreditCoinsSerializer,
    DebitCoinsSerializer,
    LockCoinsSerializer,
    UnlockCoinsSerializer,
    TransferCoinsSerializer,
    WalletTransactionLedgerSerializer,
    UserCoinPurchaseRequestCreateSerializer,
    CoinPurchaseRequestListSerializer,
    CoinPurchaseRequestDetailSerializer,
    AgentApprovePurchaseRequestSerializer,
    AgentRejectPurchaseRequestSerializer,
    UserCoinSellingRequestCreateSerializer,
    CoinSellingRequestListSerializer,
    CoinSellingRequestDetailSerializer,
    AgentApproveSellingRequestSerializer,
    AgentConfirmPaymentSellingRequestSerializer,
    AgentRejectSellingRequestSerializer,
    UserCancelSellingRequestSerializer,
)
from apps.accounts.permissions import IsAdminRole, IsAgentOrAdmin, IsAgentRole

User = get_user_model()


def standard_response(success=True, message="", data=None, errors=None, status_code=status.HTTP_200_OK):
    payload = {
        "success": success,
        "message": message,
    }
    if data is not None:
        payload["data"] = data
    if errors is not None:
        payload["errors"] = errors
    return Response(payload, status=status_code)


def get_purchase_request_or_404(request_id):
    """Resolve by numeric id or public request_id without ValueError on strings."""
    coin_req = get_purchase_request(request_id)
    if coin_req is None:
        raise Http404("Coin purchase request not found.")
    return coin_req


def get_selling_request_or_404(request_id):
    """Resolve by numeric id or public request_id without ValueError on strings."""
    selling_req = get_selling_request(request_id)
    if selling_req is None:
        raise Http404("Coin selling request not found.")
    return selling_req


class StandardResultsSetPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


# ============================================================================
# 1. Get Wallet Balance API (Requirement 2)
# ============================================================================

class WalletBalanceView(APIView):
    """
    2. Get wallet balance API:
    Retrieves the user's coin wallet breakdown.
    """
    permission_classes = [AllowAny]
    # Balance is polled by the UI; give it a dedicated per-minute scope
    # instead of the global 2000/day user cap.
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'wallet_balance'

    def get(self, request):
        import re
        user = request.user if (request.user and request.user.is_authenticated) else None
        if user is None:
            username = (request.query_params.get('username') or '').strip()
            mobile = re.sub(r'\D', '', (request.query_params.get('mobile_number') or '').strip())
            if username:
                user = User.objects.filter(username__iexact=username).first()
            if user is None and len(mobile) >= 10:
                user = User.objects.filter(phone__endswith=mobile[-10:]).first()
            if user is None:
                return standard_response(
                    success=False,
                    message="Authentication credentials were not provided.",
                    errors={"detail": "Authentication credentials were not provided."},
                    status_code=status.HTTP_401_UNAUTHORIZED,
                )

        wallet = WalletService.get_or_create_wallet(user)
        serializer = WalletBalanceSerializer(wallet)
        return standard_response(
            success=True,
            message="Wallet balance retrieved successfully.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )


class UserWalletBalanceAdminView(APIView):
    """
    Admin or Managing Agent views a specific user's wallet balance.
    Agent is restricted strictly to players registered under their agency.
    """
    permission_classes = [IsAgentOrAdmin]

    def get(self, request, user_id):
        target_user = get_object_or_404(User, id=user_id)

        # Enforce Agent isolation
        if request.user.is_agent_role and not request.user.is_admin_role:
            if not hasattr(target_user, 'user_profile') or target_user.user_profile.agent != request.user:
                raise PermissionDenied("Access denied. You can only view wallet balances of your downline users.")

        wallet = WalletService.get_or_create_wallet(target_user)
        serializer = WalletBalanceSerializer(wallet)
        return standard_response(
            success=True,
            message=f"Wallet balance for user '{target_user.username}' retrieved.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )


# ============================================================================
# 2. Credit Coins API (Requirement 3)
# ============================================================================

class CreditCoinsView(APIView):
    """
    3. Credit coins API:
    Adds coins to available_coins and records an auditable CREDIT ledger entry.
    Admin can credit any user. Agent can credit downline players.
    """
    permission_classes = [IsAgentOrAdmin]

    def post(self, request):
        serializer = CreditCoinsSerializer(data=request.data)
        if serializer.is_valid():
            vdata = serializer.validated_data
            target_user_id = vdata.get('user_id')

            if target_user_id:
                target_user = get_object_or_404(User, id=target_user_id)
                # Agent check
                if request.user.is_agent_role and not request.user.is_admin_role:
                    if not hasattr(target_user, 'user_profile') or target_user.user_profile.agent != request.user:
                        raise PermissionDenied("Access denied. You can only credit coins to your own downline players.")
            else:
                target_user = request.user

            try:
                wallet, tx = WalletService.credit_coins(
                    user=target_user,
                    amount=vdata['amount'],
                    category=vdata.get('category', WalletTransaction.Category.DEPOSIT),
                    description=vdata.get('description', ''),
                    reference_id=vdata.get('reference_id', ''),
                    performed_by=request.user
                )
                return standard_response(
                    success=True,
                    message=f"Successfully credited {vdata['amount']} coins to {target_user.username}.",
                    data={
                        "wallet": WalletBalanceSerializer(wallet).data,
                        "transaction": WalletTransactionLedgerSerializer(tx).data,
                    },
                    status_code=status.HTTP_200_OK
                )
            except (InsufficientBalanceException, WalletFrozenException, DjangoValidationError) as e:
                return standard_response(
                    success=False,
                    message="Credit failed.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid credit request.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


# ============================================================================
# 3. Debit Coins API (Requirement 4, 7, 8)
# ============================================================================

class DebitCoinsView(APIView):
    """
    4. Debit coins API:
    7. Validates insufficient balance.
    8. Prevents negative balances.
    Deducts coins from available_coins and records an auditable DEBIT ledger entry.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = DebitCoinsSerializer(data=request.data)
        if serializer.is_valid():
            vdata = serializer.validated_data
            target_user_id = vdata.get('user_id')

            if target_user_id and target_user_id != request.user.id:
                # Only admin or agent can debit other users
                if not (request.user.is_admin_role or request.user.is_agent_role):
                    raise PermissionDenied("You cannot debit coins from another user's wallet.")
                target_user = get_object_or_404(User, id=target_user_id)
                if request.user.is_agent_role and not request.user.is_admin_role:
                    if not hasattr(target_user, 'user_profile') or target_user.user_profile.agent != request.user:
                        raise PermissionDenied("Access denied. You can only debit coins from your downline players.")
            else:
                target_user = request.user

            try:
                wallet, tx = WalletService.debit_coins(
                    user=target_user,
                    amount=vdata['amount'],
                    category=vdata.get('category', WalletTransaction.Category.WITHDRAWAL),
                    description=vdata.get('description', ''),
                    reference_id=vdata.get('reference_id', ''),
                    performed_by=request.user
                )
                return standard_response(
                    success=True,
                    message=f"Successfully debited {vdata['amount']} coins from {target_user.username}.",
                    data={
                        "wallet": WalletBalanceSerializer(wallet).data,
                        "transaction": WalletTransactionLedgerSerializer(tx).data,
                    },
                    status_code=status.HTTP_200_OK
                )
            except (InsufficientBalanceException, WalletFrozenException, DjangoValidationError) as e:
                return standard_response(
                    success=False,
                    message="Debit failed.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid debit request.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


# ============================================================================
# 4. Lock Coins API (Requirement 5)
# ============================================================================

class LockCoinsView(APIView):
    """
    5. Lock coins API:
    Moves coins from available_coins to locked_coins (e.g. entering game room or withdrawal hold).
    7. Validates insufficient balance.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LockCoinsSerializer(data=request.data)
        if serializer.is_valid():
            vdata = serializer.validated_data
            target_user_id = vdata.get('user_id')

            if target_user_id and target_user_id != request.user.id:
                if not request.user.is_admin_role:
                    raise PermissionDenied("Only administrators can lock coins on behalf of another user.")
                target_user = get_object_or_404(User, id=target_user_id)
            else:
                target_user = request.user

            try:
                wallet, tx = WalletService.lock_coins(
                    user=target_user,
                    amount=vdata['amount'],
                    category=vdata.get('category', WalletTransaction.Category.GAME_BET),
                    description=vdata.get('description', ''),
                    reference_id=vdata.get('reference_id', ''),
                    performed_by=request.user
                )
                return standard_response(
                    success=True,
                    message=f"Successfully locked {vdata['amount']} coins.",
                    data={
                        "wallet": WalletBalanceSerializer(wallet).data,
                        "transaction": WalletTransactionLedgerSerializer(tx).data,
                    },
                    status_code=status.HTTP_200_OK
                )
            except (InsufficientBalanceException, WalletFrozenException, DjangoValidationError) as e:
                return standard_response(
                    success=False,
                    message="Lock failed.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid lock request.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


# ============================================================================
# 5. Unlock Coins API (Requirement 6)
# ============================================================================

class UnlockCoinsView(APIView):
    """
    6. Unlock coins API:
    Moves coins from locked_coins back to available_coins (e.g. game refund or cancellation).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = UnlockCoinsSerializer(data=request.data)
        if serializer.is_valid():
            vdata = serializer.validated_data
            target_user_id = vdata.get('user_id')

            if target_user_id and target_user_id != request.user.id:
                if not request.user.is_admin_role:
                    raise PermissionDenied("Only administrators can unlock coins on behalf of another user.")
                target_user = get_object_or_404(User, id=target_user_id)
            else:
                target_user = request.user

            try:
                wallet, tx = WalletService.unlock_coins(
                    user=target_user,
                    amount=vdata['amount'],
                    category=vdata.get('category', WalletTransaction.Category.REFUND),
                    description=vdata.get('description', ''),
                    reference_id=vdata.get('reference_id', ''),
                    performed_by=request.user
                )
                return standard_response(
                    success=True,
                    message=f"Successfully unlocked {vdata['amount']} coins.",
                    data={
                        "wallet": WalletBalanceSerializer(wallet).data,
                        "transaction": WalletTransactionLedgerSerializer(tx).data,
                    },
                    status_code=status.HTTP_200_OK
                )
            except (InsufficientBalanceException, WalletFrozenException, DjangoValidationError) as e:
                return standard_response(
                    success=False,
                    message="Unlock failed.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid unlock request.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


# ============================================================================
# 6. Coin Transfer API (Agent to Player / Peer to Peer)
# ============================================================================

class TransferCoinsView(APIView):
    """
    Transfers available coins from authenticated sender to a receiver.
    Deadlock-safe with select_for_update().
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = TransferCoinsSerializer(data=request.data)
        if serializer.is_valid():
            vdata = serializer.validated_data
            identifier = vdata['receiver_identifier'].strip()

            receiver = (
                User.objects.filter(username__iexact=identifier).first()
                or User.objects.filter(email__iexact=identifier).first()
                or User.objects.filter(phone=identifier).first()
            )

            if not receiver:
                return standard_response(
                    success=False,
                    message="Receiver not found.",
                    errors={"receiver_identifier": "No user matches the provided identifier."},
                    status_code=status.HTTP_404_NOT_FOUND
                )

            # If sender is an Agent, ensure they can transfer to their downline players (or anyone if policy allows)
            if request.user.is_agent_role and not request.user.is_admin_role:
                if hasattr(receiver, 'user_profile') and receiver.user_profile.agent != request.user:
                    raise PermissionDenied("Agents can only transfer coins to players registered under their agency.")

            try:
                sender_wallet, receiver_wallet, s_tx, r_tx = WalletService.transfer_coins(
                    sender=request.user,
                    receiver=receiver,
                    amount=vdata['amount'],
                    description=vdata.get('description', ''),
                    performed_by=request.user
                )
                return standard_response(
                    success=True,
                    message=f"Successfully transferred {vdata['amount']} coins to {receiver.username}.",
                    data={
                        "sender_balance": WalletBalanceSerializer(sender_wallet).data,
                        "transaction_id": str(s_tx.tx_id),
                    },
                    status_code=status.HTTP_200_OK
                )
            except (InsufficientBalanceException, WalletFrozenException, DjangoValidationError) as e:
                return standard_response(
                    success=False,
                    message="Transfer failed.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid transfer request.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


# ============================================================================
# 7. Wallet Transaction History & Auditable Ledger (Requirement 9)
# ============================================================================

class WalletTransactionHistoryView(APIView):
    """
    9. Maintain complete wallet transaction history API:
    Returns paginated, immutable audit ledger history for the authenticated user.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        queryset = WalletTransaction.objects.filter(user=request.user).order_by('-created_at')

        # Filter by type (CREDIT, DEBIT, LOCK, UNLOCK)
        tx_type = request.query_params.get('type')
        if tx_type:
            queryset = queryset.filter(transaction_type__iexact=tx_type.strip())

        # Filter by category
        category = request.query_params.get('category')
        if category:
            queryset = queryset.filter(category__iexact=category.strip())

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = WalletTransactionLedgerSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Wallet transaction history retrieved successfully.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data
            },
            status_code=status.HTTP_200_OK
        )


# ============================================================================
# 8. User Coin Purchase Request Module Views (Player -> Agent Workflow)
# ============================================================================

class UserCoinPurchaseRequestListCreateView(APIView):
    """
    Business flow 1, 2, 3, 5:
    - POST: Player submits a coin purchase request to their assigned agent.
    - GET: List coin purchase requests:
        - Player: views their own purchase requests.
        - Agent: views pending/approved/rejected requests from their downline players.
        - Admin: views all requests platform-wide.
    """
    permission_classes = [AllowAny]

    def _resolve_user(self, request):
        import re
        if request.user and request.user.is_authenticated:
            return request.user
        username = str(request.data.get('username') or request.query_params.get('username') or '').strip()
        mobile = re.sub(r'\D', '', str(request.data.get('mobile_number') or request.query_params.get('mobile_number') or '').strip())
        u = None
        if username:
            u = User.objects.filter(username__iexact=username).first()
        if u is None and len(mobile) >= 10:
            u = User.objects.filter(phone__endswith=mobile[-10:]).first()
        return u

    def get(self, request):
        req_user = self._resolve_user(request)
        if req_user is None:
            return standard_response(
                success=False,
                message="Authentication credentials were not provided.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        status_filter = request.query_params.get('status')
        search_query = request.query_params.get('search')

        qs = UserCoinPurchaseService.get_requests_queryset(
            user=req_user,
            status_filter=status_filter,
            search_query=search_query
        )

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        serializer = CoinPurchaseRequestListSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Coin purchase requests retrieved successfully.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data,
            },
            status_code=status.HTTP_200_OK
        )

    def post(self, request):
        req_user = self._resolve_user(request)
        if req_user is None:
            return standard_response(
                success=False,
                message="Authentication credentials were not provided.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        if not req_user.is_user_role:
            raise PermissionDenied("Only registered players are permitted to submit coin purchase requests.")

        serializer = UserCoinPurchaseRequestCreateSerializer(data=request.data)
        if serializer.is_valid():
            try:
                coin_req = UserCoinPurchaseService.submit_purchase_request(
                    user=req_user,
                    data=serializer.validated_data
                )
                return standard_response(
                    success=True,
                    message=f"Coin purchase request '{coin_req.request_id}' submitted successfully to Agent '{coin_req.agent.username}'. Awaiting agent payment verification.",
                    data=CoinPurchaseRequestDetailSerializer(coin_req).data,
                    status_code=status.HTTP_201_CREATED
                )
            except (PermissionDenied, DjangoValidationError) as e:
                err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
                return standard_response(
                    success=False,
                    message="Failed to submit coin purchase request.",
                    errors=err_payload,
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid coin purchase request payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class UserCoinPurchaseRequestDetailView(APIView):
    """
    View individual coin purchase request details with payment metadata and audit trail.
    - Player: can view their own request.
    - Agent: can view requests from their assigned downline users.
    - Admin: can view any request.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, request_id):
        coin_req = get_purchase_request_or_404(request_id)

        # Enforce downline isolation
        if request.user.is_user_role:
            if coin_req.user != request.user:
                raise PermissionDenied("Access denied. You can only view your own purchase requests.")
        elif request.user.is_agent_role and not request.user.is_admin_role:
            if coin_req.agent != request.user:
                raise PermissionDenied("Access denied. You can only view requests submitted to your agency.")

        serializer = CoinPurchaseRequestDetailSerializer(coin_req)
        return standard_response(
            success=True,
            message=f"Coin purchase request '{coin_req.request_id}' retrieved.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )


class AgentApproveCoinPurchaseRequestView(APIView):
    """
    Business flow 6, 7, 8, 10:
    Agent manually verifies payment and approves the request:
    - Row-level locking on request entity.
    - Duplicate approval strictly prevented.
    - Agent wallet balance checked (must have sufficient coins).
    - Coins deducted from Agent wallet and credited to Player wallet.
    - Double-entry ledger history created for both accounts.
    - Player receives in-app approval notification.
    """
    permission_classes = [IsAgentOrAdmin]

    def post(self, request, request_id):
        serializer = AgentApprovePurchaseRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        agent_remarks = serializer.validated_data.get('agent_remarks', '')

        try:
            coin_req, sender_tx, receiver_tx = UserCoinPurchaseService.approve_purchase_request(
                request_id=request_id,
                agent_user=request.user,
                agent_remarks=agent_remarks
            )
            return standard_response(
                success=True,
                message=f"Request {coin_req.request_id} approved. Successfully transferred {coin_req.amount} coins to player '{coin_req.user.username}'.",
                data={
                    "request": CoinPurchaseRequestDetailSerializer(coin_req).data,
                    "agent_debit_transaction_id": str(sender_tx.tx_id),
                    "player_credit_transaction_id": str(receiver_tx.tx_id),
                    "transferred_coins": str(coin_req.amount),
                    "agent_available_balance": str(coin_req.agent.wallet.available_coins),
                    "player_available_balance": str(coin_req.user.wallet.available_coins),
                },
                status_code=status.HTTP_200_OK
            )
        except (InsufficientBalanceException, WalletFrozenException, DjangoValidationError) as e:
            err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
            return standard_response(
                success=False,
                message="Approval failed.",
                errors=err_payload,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )


class AgentRejectCoinPurchaseRequestView(APIView):
    """
    Business flow 6, 7, 9:
    Agent manually verifies payment and rejects request:
    - Status set to REJECTED.
    - Rejection reason stored in agent_remarks.
    - No coins deducted or credited.
    - Player receives in-app rejection notification.
    """
    permission_classes = [IsAgentOrAdmin]

    def post(self, request, request_id):
        serializer = AgentRejectPurchaseRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Rejection remarks are required.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        agent_remarks = serializer.validated_data['agent_remarks']

        try:
            coin_req = UserCoinPurchaseService.reject_purchase_request(
                request_id=request_id,
                agent_user=request.user,
                agent_remarks=agent_remarks
            )
            return standard_response(
                success=True,
                message=f"Request {coin_req.request_id} has been rejected.",
                data=CoinPurchaseRequestDetailSerializer(coin_req).data,
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
            return standard_response(
                success=False,
                message="Rejection failed.",
                errors=err_payload,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )


class UserCancelCoinPurchaseRequestView(APIView):
    """
    Player cancels their own pending coin purchase request.
    No coins are reserved for a purchase request, so only the request state changes.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, request_id):
        serializer = UserCancelSellingRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cancel_reason = serializer.validated_data.get('cancel_reason', '')

        try:
            coin_req = UserCoinPurchaseService.cancel_purchase_request(
                request_id=request_id,
                user=request.user,
                cancel_reason=cancel_reason
            )
            return standard_response(
                success=True,
                message=f"Coin purchase request {coin_req.request_id} has been cancelled.",
                data=CoinPurchaseRequestDetailSerializer(coin_req).data,
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
            return standard_response(
                success=False,
                message="Cancellation failed.",
                errors=err_payload,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )


# ============================================================================
# User Coin Selling Request Module (Player -> Assigned Agent Selling / Cashout Flow)
# ============================================================================

class UserCoinSellingRequestListCreateView(APIView):
    """
    Business flow 1, 2, 3, 5:
    - GET: List coin selling requests (Player sees own, Agent sees downline, Admin sees all).
      Supports filtering by ?status= and ?search=.
    - POST: Player enters coins to sell and submits selling request.
      Backend reserves requested coins in player's wallet and notifies agent.
    """
    permission_classes = [AllowAny]

    def _resolve_user(self, request):
        import re
        if request.user and request.user.is_authenticated:
            return request.user
        username = str(request.data.get('username') or request.query_params.get('username') or '').strip()
        mobile = re.sub(r'\D', '', str(request.data.get('mobile_number') or request.query_params.get('mobile_number') or '').strip())
        u = None
        if username:
            u = User.objects.filter(username__iexact=username).first()
        if u is None and len(mobile) >= 10:
            u = User.objects.filter(phone__endswith=mobile[-10:]).first()
        return u

    def get(self, request):
        req_user = self._resolve_user(request)
        if req_user is None:
            return standard_response(
                success=False,
                message="Authentication credentials were not provided.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        status_filter = request.query_params.get('status')
        search_query = request.query_params.get('search')

        try:
            queryset = UserCoinSellingService.get_requests_queryset(
                user=req_user,
                status_filter=status_filter,
                search_query=search_query
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = CoinSellingRequestListSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Coin selling requests retrieved successfully.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data
            },
            status_code=status.HTTP_200_OK
        )

    def post(self, request):
        req_user = self._resolve_user(request)
        if req_user is None:
            return standard_response(
                success=False,
                message="Authentication credentials were not provided.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        if not req_user.is_user_role:
            raise PermissionDenied("Only registered players are permitted to submit coin selling requests.")

        serializer = UserCoinSellingRequestCreateSerializer(data=request.data)
        if serializer.is_valid():
            try:
                selling_req = UserCoinSellingService.submit_selling_request(
                    user=req_user,
                    data=serializer.validated_data
                )
                return standard_response(
                    success=True,
                    message=f"Coin selling request '{selling_req.request_id}' submitted successfully. {selling_req.amount} coins have been reserved in your wallet.",
                    data=CoinSellingRequestDetailSerializer(selling_req).data,
                    status_code=status.HTTP_201_CREATED
                )
            except (InsufficientBalanceException, WalletFrozenException, DjangoValidationError) as e:
                err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
                return standard_response(
                    success=False,
                    message="Failed to submit coin selling request.",
                    errors=err_payload,
                    status_code=status.HTTP_400_BAD_REQUEST
                )
            except PermissionDenied as e:
                return standard_response(
                    success=False,
                    message=str(e),
                    status_code=status.HTTP_403_FORBIDDEN
                )

        return standard_response(
            success=False,
            message="Invalid coin selling request payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class UserCoinSellingRequestDetailView(APIView):
    """
    View details of an individual coin selling request:
    - Player: can view their own requests.
    - Agent: can view requests submitted by their assigned downline users.
    - Admin: can view all platform requests.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, request_id):
        selling_req = get_selling_request_or_404(request_id)

        # Enforce downline isolation
        if request.user.is_user_role:
            if selling_req.user != request.user:
                raise PermissionDenied("Access denied. You can only view your own coin selling requests.")
        elif request.user.is_agent_role and not request.user.is_admin_role:
            if selling_req.agent != request.user:
                raise PermissionDenied("Access denied. You can only view requests submitted to your agency.")

        serializer = CoinSellingRequestDetailSerializer(selling_req)
        return standard_response(
            success=True,
            message=f"Coin selling request '{selling_req.request_id}' retrieved.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )


class AgentApproveCoinSellingRequestView(APIView):
    """
    Business flow 6 & 7:
    Agent approves coin selling request:
    - Reserved coins are transferred from player's locked balance to agent's wallet.
    - If payment_reference is provided in body, status becomes PAYMENT_COMPLETED.
    - If not provided, status becomes PAYMENT_PENDING.
    - Player receives an in-app approval notification.
    """
    permission_classes = [IsAgentOrAdmin]

    def post(self, request, request_id):
        serializer = AgentApproveSellingRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vdata = serializer.validated_data
        payment_reference = vdata.get('payment_reference', '')
        payment_mode = vdata.get('payment_mode', '')
        agent_remarks = vdata.get('agent_remarks', '')
        payment_proof = request.FILES.get('payment_proof')

        try:
            selling_req, s_tx, r_tx = UserCoinSellingService.approve_selling_request(
                request_id=request_id,
                agent_user=request.user,
                payment_reference=payment_reference,
                payment_mode=payment_mode,
                payment_proof=payment_proof,
                agent_remarks=agent_remarks
            )
            return standard_response(
                success=True,
                message=f"Request {selling_req.request_id} approved. Successfully transferred {selling_req.amount} reserved coins to agent wallet.",
                data={
                    "request": CoinSellingRequestDetailSerializer(selling_req).data,
                    "player_debit_transaction_id": str(s_tx.tx_id),
                    "agent_credit_transaction_id": str(r_tx.tx_id),
                    "transferred_coins": str(selling_req.amount),
                    "player_wallet": {
                        "available_coins": str(selling_req.user.wallet.available_coins),
                        "locked_coins": str(selling_req.user.wallet.locked_coins),
                    },
                    "agent_wallet": {
                        "available_coins": str(selling_req.agent.wallet.available_coins),
                        "locked_coins": str(selling_req.agent.wallet.locked_coins),
                    }
                },
                status_code=status.HTTP_200_OK
            )
        except (InsufficientBalanceException, WalletFrozenException, DjangoValidationError) as e:
            err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
            return standard_response(
                success=False,
                message="Approval failed.",
                errors=err_payload,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )


class AgentConfirmPaymentCoinSellingRequestView(APIView):
    """
    Business flow 8:
    Agent records external payment reference and confirms payment:
    - Transitions status from APPROVED or PAYMENT_PENDING to PAYMENT_COMPLETED.
    - Stores UTR reference, payment mode, receipt proof, and confirmation timestamp.
    - Player receives payment confirmation notification.
    """
    permission_classes = [IsAgentOrAdmin]

    def post(self, request, request_id):
        serializer = AgentConfirmPaymentSellingRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Payment reference is required to confirm payment.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        vdata = serializer.validated_data
        payment_reference = vdata['payment_reference']
        payment_mode = vdata.get('payment_mode', '')
        agent_remarks = vdata.get('agent_remarks', '')
        payment_proof = request.FILES.get('payment_proof')

        try:
            selling_req = UserCoinSellingService.confirm_payment(
                request_id=request_id,
                agent_user=request.user,
                payment_reference=payment_reference,
                payment_mode=payment_mode,
                payment_proof=payment_proof,
                agent_remarks=agent_remarks
            )
            return standard_response(
                success=True,
                message=f"Payment confirmed for request {selling_req.request_id}. Status is now PAYMENT_COMPLETED.",
                data=CoinSellingRequestDetailSerializer(selling_req).data,
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
            return standard_response(
                success=False,
                message="Payment confirmation failed.",
                errors=err_payload,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )


class AgentRejectCoinSellingRequestView(APIView):
    """
    Business flow 6 & 10:
    Agent rejects selling request:
    - Reserved coins are released back to user's available balance.
    - Status set to REJECTED.
    - Reason stored in agent_remarks.
    - Player receives rejection notification.
    """
    permission_classes = [IsAgentOrAdmin]

    def post(self, request, request_id):
        serializer = AgentRejectSellingRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Rejection remarks are required.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        agent_remarks = serializer.validated_data['agent_remarks']

        try:
            selling_req = UserCoinSellingService.reject_selling_request(
                request_id=request_id,
                agent_user=request.user,
                agent_remarks=agent_remarks
            )
            return standard_response(
                success=True,
                message=f"Request {selling_req.request_id} has been rejected. {selling_req.amount} reserved coins released back to user available balance.",
                data=CoinSellingRequestDetailSerializer(selling_req).data,
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
            return standard_response(
                success=False,
                message="Rejection failed.",
                errors=err_payload,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )


class UserCancelCoinSellingRequestView(APIView):
    """
    Player cancels their pending selling request:
    - Reserved coins are released back to available balance.
    - Status set to CANCELLED.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, request_id):
        serializer = UserCancelSellingRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cancel_reason = serializer.validated_data.get('cancel_reason', '')

        try:
            selling_req = UserCoinSellingService.cancel_selling_request(
                request_id=request_id,
                user=request.user,
                cancel_reason=cancel_reason
            )
            return standard_response(
                success=True,
                message=f"Coin selling request {selling_req.request_id} has been cancelled. Reserved coins released.",
                data=CoinSellingRequestDetailSerializer(selling_req).data,
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
            return standard_response(
                success=False,
                message="Cancellation failed.",
                errors=err_payload,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )

