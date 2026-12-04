"""
Andhra Bhar Business Logic Service.
Handles game creation, wallet atomic deductions, live status, dealing cards, and winner settlement.
"""
import random
import uuid
from decimal import Decimal
from typing import Dict, Any, Tuple, List
from django.db import transaction
from django.utils import timezone
from core.exceptions.base import (
    ValidationException,
    InsufficientBalanceException,
    EntityNotFoundException,
    PermissionDeniedException,
)
from apps.wallet.services import WalletService
from apps.wallet.models import WalletTransaction
from ..constants import (
    AndhraBharSelection,
    GameRoundStatus,
    DEFAULT_COUNTDOWN_SECONDS,
    MIN_COUNTDOWN_SECONDS,
    MAX_COUNTDOWN_SECONDS,
    MIN_BET_AMOUNT,
    PAYOUT_MULTIPLIER,
)
from ..repositories.andhra_bhar_repository import AndhraBharRepository


SUITS = [
    {"suit": "hearts", "symbol": "♥", "is_red": True},
    {"suit": "diamonds", "symbol": "♦", "is_red": True},
    {"suit": "clubs", "symbol": "♣", "is_red": False},
    {"suit": "spades", "symbol": "♠", "is_red": False},
]

RANKS = [
    {"rank": "A", "value": 1},
    {"rank": "2", "value": 2},
    {"rank": "3", "value": 3},
    {"rank": "4", "value": 4},
    {"rank": "5", "value": 5},
    {"rank": "6", "value": 6},
    {"rank": "7", "value": 7},
    {"rank": "8", "value": 8},
    {"rank": "9", "value": 9},
    {"rank": "10", "value": 10},
    {"rank": "J", "value": 11},
    {"rank": "Q", "value": 12},
    {"rank": "K", "value": 13},
]


def generate_random_card():
    """Generates a random card object."""
    r = random.choice(RANKS)
    s = random.choice(SUITS)
    return {
        "rank": r["rank"],
        "value": r["value"],
        "suit": s["suit"],
        "symbol": s["symbol"],
        "is_red": s["is_red"],
        "display": f"{r['rank']}{s['symbol']}"
    }


class AndhraBharService:
    """Core service for Andhra Bhar gameplay."""

    @staticmethod
    def _assert_caller_allowed(game_round, user) -> None:
        """Only the round owner (or an admin) may read status or declare a result."""
        if not user:
            raise PermissionDeniedException(message="Authentication is required for this game round.")
        if (
            getattr(user, 'is_admin_role', False)
            or getattr(user, 'is_staff', False)
            or getattr(user, 'is_superuser', False)
            or getattr(getattr(user, 'role', None), 'upper', lambda: '')() == 'ADMIN'
        ):
            return
        if game_round.user_id != user.id:
            raise PermissionDeniedException(message="This game round belongs to another player.")

    @classmethod
    @transaction.atomic
    def create_game(
        cls,
        user,
        selection: str,
        bet_amount: Any,
        countdown: int = DEFAULT_COUNTDOWN_SECONDS
    ) -> Dict[str, Any]:
        """
        Creates game round:
        1. Validates selection ('ANDHRA' or 'BHAR').
        2. Validates bet amount > 0.
        3. Validates sufficient wallet balance.
        4. Atomically deducts bet amount from wallet under lock.
        5. Spawns GameRound with game_id and countdown.
        """
        # Validate selection
        clean_selection = (selection or '').strip().upper()
        if clean_selection not in [c[0] for c in AndhraBharSelection.choices]:
            raise ValidationException(message="Invalid selection. Please choose either 'ANDHRA' or 'BHAR'.")

        # Validate bet amount
        try:
            amount = Decimal(str(bet_amount))
        except Exception:
            raise ValidationException(message="Please set a valid bet amount before starting the game.")

        if amount <= Decimal('0.00'):
            raise ValidationException(message="Please set a bet amount before starting the game.")

        if amount < MIN_BET_AMOUNT:
            raise ValidationException(message=f"Minimum bet amount is ₹{MIN_BET_AMOUNT}.")
        from apps.games.services.game_config_guard import GameConfigGuard
        GameConfigGuard.validate_game_bet('andar-bahar', amount)

        # Check countdown bounds (5s to 10s)
        countdown_secs = max(MIN_COUNTDOWN_SECONDS, min(MAX_COUNTDOWN_SECONDS, int(countdown or DEFAULT_COUNTDOWN_SECONDS)))

        # Validate wallet balance
        wallet = WalletService.get_or_create_wallet(user)
        if wallet.available_coins < amount:
            raise InsufficientBalanceException(
                message=f"Insufficient balance. Current balance is ₹{wallet.available_coins:.2f} Coins, needed ₹{amount:.2f} Coins."
            )

        # Generate unique game ID: e.g. GAME001 or GAME-YYYYMMDD-HEX
        game_id = f"GAME{timezone.now().strftime('%m%d%H%M%S')}{uuid.uuid4().hex[:4].upper()}"

        # Register 15-second Admin Result Override window
        from apps.games.services.result_control_service import GameResultControlService
        GameResultControlService.register_pending_round(
            game_type='ANDHRA_BHAR',
            round_id=game_id,
            user=user,
            user_selection=clean_selection,
            bet_amount=amount,
            window_seconds=17,
        )

        # Atomically deduct bet amount
        wallet, tx = WalletService.debit_coins(
            user=user,
            amount=amount,
            category=WalletTransaction.Category.GAME_BET,
            reference_id=f"AB-{game_id}",
            description=f"Andhra Bhar Bet on {clean_selection} (Game #{game_id})"
        )

        # Pick random initial Joker card
        joker = generate_random_card()

        # Create GameRound
        game_round = AndhraBharRepository.create_game(
            user=user,
            game_id=game_id,
            selection=clean_selection,
            bet_amount=amount,
            countdown_seconds=countdown_secs,
            joker_card=joker
        )

        return {
            "gameId": game_round.game_id,
            "status": game_round.game_status,
            "countdown": game_round.countdown_seconds,
            "selection": game_round.selected_side,
            "betAmount": float(game_round.bet_amount),
            "walletBalance": float(wallet.available_coins),
            "jokerCard": game_round.joker_card
        }

    @classmethod
    def get_game_status(cls, game_id: str, user=None) -> Dict[str, Any]:
        """Fetches live countdown and status for a game."""
        game_round = AndhraBharRepository.get_by_game_id(game_id)
        if not game_round:
            raise EntityNotFoundException(message=f"Game round '{game_id}' not found.")
        cls._assert_caller_allowed(game_round, user)

        is_completed = (game_round.game_status == GameRoundStatus.COMPLETED)
        return {
            "gameId": game_round.game_id,
            "remainingTime": game_round.remaining_time,
            "status": "COMPLETED" if is_completed else "RUNNING",
            "selection": game_round.selected_side,
            "betAmount": float(game_round.bet_amount),
            "jokerCard": game_round.joker_card
        }

    @classmethod
    @transaction.atomic
    def declare_result(cls, game_id: str, user=None) -> Dict[str, Any]:
        """
        Declares outcome, calculates win/loss, credits wallet if win, and stops timer:
        - If already completed, returns the settled result idempotently.
        - Otherwise, generates dealt cards matching Joker, updates DB, and credits wallet.
        """
        game_round = AndhraBharRepository.get_by_game_id(game_id, lock=True)
        if not game_round:
            raise EntityNotFoundException(message=f"Game round '{game_id}' not found.")
        cls._assert_caller_allowed(game_round, user)

        # Idempotent response if already settled
        if game_round.game_status == GameRoundStatus.COMPLETED:
            user_wallet = WalletService.get_or_create_wallet(game_round.user)
            is_win = (game_round.selected_side == game_round.result)
            return {
                "gameId": game_round.game_id,
                "selection": game_round.selected_side,
                "result": game_round.result,
                "status": "WIN" if is_win else "LOSS",
                "betAmount": float(game_round.bet_amount),
                "winAmount": float(game_round.payout_amount),
                "winningSide": game_round.result,
                "jokerCard": game_round.joker_card,
                "winningCard": game_round.winning_card,
                "andhraCards": game_round.andhra_cards,
                "bharCards": game_round.bhar_cards,
                "walletBalance": float(user_wallet.available_coins)
            }

        # Resolve target winning side: Admin override (if declared) else 10-round Bot/User pattern
        from apps.games.services.result_control_service import GameResultControlService
        target_winning_side, _outcome_tag = GameResultControlService.resolve_round_outcome(
            game_type='ANDHRA_BHAR',
            round_id=game_round.game_id,
            user_selection=game_round.selected_side,
            all_sides=["ANDHRA", "BHAR"],
        )

        # Deal cards matching the Joker and landing on target_winning_side
        joker = game_round.joker_card or generate_random_card()
        target_value = joker["value"]

        andhra_cards: List[dict] = []
        bhar_cards: List[dict] = []
        winning_side = target_winning_side
        winning_card = None

        non_matching = lambda: next(
            c for c in (generate_random_card() for _ in range(20)) if c["value"] != target_value
        )
        # Deal a few alternating non-matching cards, then land the matching card on target_winning_side
        rounds_before_hit = random.randint(1, 3)
        for _ in range(rounds_before_hit):
            andhra_cards.append(non_matching())
            bhar_cards.append(non_matching())

        matching_suit = random.choice([s for s in SUITS if s["symbol"] != joker.get("symbol")])
        winning_card = {
            "rank": joker["rank"],
            "value": joker["value"],
            "suit": matching_suit["suit"],
            "symbol": matching_suit["symbol"],
            "is_red": matching_suit["is_red"],
        }
        if target_winning_side == "ANDHRA":
            andhra_cards.append(winning_card)
        else:
            andhra_cards.append(non_matching())
            bhar_cards.append(winning_card)

        if not winning_side:
            # Guarantee match on chosen random side if deck simulation ran out
            winning_side = random.choice(["ANDHRA", "BHAR"])
            matching_suit = random.choice([s for s in SUITS if s["symbol"] != joker.get("symbol")])
            winning_card = {
                "rank": joker["rank"],
                "value": joker["value"],
                "suit": matching_suit["suit"],
                "symbol": matching_suit["symbol"],
                "is_red": matching_suit["is_red"],
                "display": f"{joker['rank']}{matching_suit['symbol']}"
            }
            if winning_side == "ANDHRA":
                andhra_cards.append(winning_card)
            else:
                bhar_cards.append(winning_card)

        # Calculate win/loss
        is_win = (game_round.selected_side == winning_side)
        gross_payout = (game_round.bet_amount * PAYOUT_MULTIPLIER) if is_win else Decimal('0.00')
        payout_amount = Decimal('0.00')
        commission_amount = Decimal('0.00')

        # Atomically credit wallet if win (deducting managing agent commission)
        wallet = WalletService.get_or_create_wallet(game_round.user)
        if is_win and gross_payout > Decimal('0.00'):
            from apps.agents.commission_service import AgentCommissionService
            dist = AgentCommissionService.distribute_win_with_commission(
                user=game_round.user,
                gross_payout=gross_payout,
                reference_id=f"AB-WIN-{game_round.game_id}",
                description=f"Andhra Bhar Win Payout on {game_round.selected_side} (Game #{game_round.game_id})",
                category=WalletTransaction.Category.GAME_WIN,
            )
            payout_amount = dist['net_user_payout']
            commission_amount = dist['commission_amount']
            wallet = dist['user_wallet']
        elif not is_win and game_round.bet_amount > Decimal('0.00'):
            from apps.agents.commission_service import AgentCommissionService
            AgentCommissionService.credit_admin_loss(
                user=game_round.user,
                loss_amount=game_round.bet_amount,
                reference_id=f"AB-LOSS-{game_round.game_id}",
                description=f"Andhra Bhar Loss on {game_round.selected_side} (Game #{game_round.game_id})",
            )

        # Complete round in database
        AndhraBharRepository.complete_game(
            game_round=game_round,
            result=winning_side,
            payout_amount=payout_amount,
            winning_card=winning_card,
            andhra_cards=andhra_cards,
            bhar_cards=bhar_cards
        )

        return {
            "gameId": game_round.game_id,
            "selection": game_round.selected_side,
            "result": winning_side,
            "status": "WIN" if is_win else "LOSS",
            "betAmount": float(game_round.bet_amount),
            "winAmount": float(payout_amount),
            "grossPayout": float(gross_payout),
            "commissionDeducted": float(commission_amount),
            "winningSide": winning_side,
            "jokerCard": joker,
            "winningCard": winning_card,
            "andhraCards": andhra_cards,
            "bharCards": bhar_cards,
            "walletBalance": float(wallet.available_coins)
        }

