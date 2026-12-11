"""
Andhra Bhar Business Logic Service.

Rounds are grouped into a shared :class:`~apps.games.models.LiveGameRound` with
a 20s betting window, a 25s manager declaration window and a 30s total cycle.
The winner is the side with the **least total stake** unless a manager or
administrator declares a side first.
"""
import random
import uuid
from decimal import Decimal
from typing import Dict, Any, List, Optional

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
from apps.games.models import LiveGameRound
from apps.games.services.live_round_service import LiveRoundService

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

    # ------------------------------------------------------------------
    # Dealing helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _build_deal(winning_side: str, joker: Optional[dict] = None):
        """Return (joker, andhra_cards, bhar_cards, winning_card) for a side."""
        joker = joker or generate_random_card()
        target_value = joker["value"]
        andhra_cards: List[dict] = []
        bhar_cards: List[dict] = []

        def non_matching():
            for _ in range(30):
                c = generate_random_card()
                if c["value"] != target_value:
                    return c
            return generate_random_card()

        for _ in range(random.randint(1, 3)):
            andhra_cards.append(non_matching())
            bhar_cards.append(non_matching())

        matching_suit = random.choice([s for s in SUITS if s["symbol"] != joker.get("symbol")])
        winning_card = {
            "rank": joker["rank"],
            "value": joker["value"],
            "suit": matching_suit["suit"],
            "symbol": matching_suit["symbol"],
            "is_red": matching_suit["is_red"],
            "display": f"{joker['rank']}{matching_suit['symbol']}",
        }
        if (winning_side or '').upper() == "ANDHRA":
            andhra_cards.append(winning_card)
        else:
            andhra_cards.append(non_matching())
            bhar_cards.append(winning_card)
        return joker, andhra_cards, bhar_cards, winning_card

    @classmethod
    def _settle_single_bet(
        cls,
        game_round,
        winning_side: str,
        joker: dict,
        andhra_cards: list,
        bhar_cards: list,
        winning_card: dict,
    ) -> dict:
        """Credit/debit a single bet row and mark it completed."""
        is_win = (game_round.selected_side == winning_side)
        gross_payout = (game_round.bet_amount * PAYOUT_MULTIPLIER) if is_win else Decimal('0.00')
        payout_amount = Decimal('0.00')
        commission_amount = Decimal('0.00')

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

        AndhraBharRepository.complete_game(
            game_round=game_round,
            result=winning_side,
            payout_amount=payout_amount,
            winning_card=winning_card,
            andhra_cards=andhra_cards,
            bhar_cards=bhar_cards,
        )
        return {
            'game_round': game_round,
            'is_win': is_win,
            'winning_side': winning_side,
            'payout': payout_amount,
            'gross_payout': gross_payout,
            'commission': commission_amount,
            'wallet': wallet,
            'joker': joker,
            'winning_card': winning_card,
            'andhra_cards': andhra_cards,
            'bhar_cards': bhar_cards,
        }

    # ------------------------------------------------------------------
    # Shared round settlement
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def settle_live_round(
        cls,
        live_round: LiveGameRound,
        winning_side: str,
        outcome_source: str = 'AUTO',
        declared_by=None,
    ) -> dict:
        """Settle every Andhra Bhar bet in a shared round with one outcome."""
        lr = LiveGameRound.objects.select_for_update().filter(pk=live_round.pk).first()
        if not lr:
            raise EntityNotFoundException(message="Live round not found.")
        if lr.status == LiveGameRound.Status.COMPLETED:
            return {'round_id': lr.round_id, 'winning_side': lr.winning_side, 'already_settled': True}
        if lr.status == LiveGameRound.Status.CANCELLED:
            raise ValidationException(message="This round has been cancelled.")

        winning_side = (winning_side or '').strip().upper()
        if winning_side not in ('ANDHRA', 'BHAR'):
            raise ValidationException(message="Winning side must be ANDHRA or BHAR.")

        from ..models import AndhraBharGameRound
        bets = list(
            AndhraBharGameRound.objects.select_for_update()
            .filter(live_round=lr, game_status=GameRoundStatus.STARTED)
            .select_related('user')
        )

        joker = None
        if bets and bets[0].joker_card:
            joker = bets[0].joker_card
        joker, andhra_cards, bhar_cards, winning_card = cls._build_deal(winning_side, joker)

        results = []
        for bet in bets:
            res = cls._settle_single_bet(
                bet, winning_side, joker, andhra_cards, bhar_cards, winning_card
            )
            results.append({
                'game_id': bet.game_id,
                'user_id': bet.user_id,
                'selection': bet.selected_side,
                'is_win': res['is_win'],
                'payout': float(res['payout']),
            })

        lr.status = LiveGameRound.Status.COMPLETED
        lr.winning_side = winning_side
        lr.outcome_source = outcome_source
        lr.declared_by = declared_by
        lr.declared_at = timezone.now()
        lr.settled_at = timezone.now()
        lr.metadata = {
            **(lr.metadata or {}),
            'joker_card': joker,
            'winning_card': winning_card,
            'settled_bets': len(results),
        }
        lr.save(update_fields=[
            'status', 'winning_side', 'outcome_source', 'declared_by',
            'declared_at', 'settled_at', 'metadata',
        ])
        return {
            'round_id': lr.round_id,
            'winning_side': winning_side,
            'outcome_source': outcome_source,
            'joker_card': joker,
            'winning_card': winning_card,
            'andhra_cards': andhra_cards,
            'bhar_cards': bhar_cards,
            'bets': results,
        }

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def create_game(
        cls,
        user,
        selection: str,
        bet_amount: Any,
        countdown: int = DEFAULT_COUNTDOWN_SECONDS
    ) -> Dict[str, Any]:
        """Join the open shared round (or open a new one) and place a bet."""
        clean_selection = (selection or '').strip().upper()
        if clean_selection not in [c[0] for c in AndhraBharSelection.choices]:
            raise ValidationException(message="Invalid selection. Please choose either 'ANDHRA' or 'BHAR'.")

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

        now = timezone.now()
        live_round = LiveRoundService.open_or_join('ANDHRA_BHAR', now=now)
        if now >= live_round.betting_closes_at:
            raise ValidationException(message="Betting is closed for this round. Press Deal Now to start the next round.")

        # Ignore client-supplied countdown; the shared round owns the timing.
        countdown_secs = max(MIN_COUNTDOWN_SECONDS, min(MAX_COUNTDOWN_SECONDS, int(countdown or DEFAULT_COUNTDOWN_SECONDS)))

        wallet = WalletService.get_or_create_wallet(user)
        if wallet.available_coins < amount:
            raise InsufficientBalanceException(
                message=f"Insufficient balance. Current balance is ₹{wallet.available_coins:.2f} Coins, needed ₹{amount:.2f} Coins."
            )

        game_id = f"GAME{timezone.now().strftime('%m%d%H%M%S')}{uuid.uuid4().hex[:4].upper()}"

        # Legacy override window kept for admin compatibility; it is not used to
        # pick a winner for the shared cycle (least-total / manager does that).
        from apps.games.services.result_control_service import GameResultControlService
        GameResultControlService.register_pending_round(
            game_type='ANDHRA_BHAR',
            round_id=game_id,
            user=user,
            user_selection=clean_selection,
            bet_amount=amount,
            window_seconds=25,
        )

        wallet, _tx = WalletService.debit_coins(
            user=user,
            amount=amount,
            category=WalletTransaction.Category.GAME_BET,
            reference_id=f"AB-{game_id}",
            description=f"Andhra Bhar Bet on {clean_selection} (Game #{game_id})"
        )

        joker = generate_random_card()
        game_round = AndhraBharRepository.create_game(
            user=user,
            game_id=game_id,
            selection=clean_selection,
            bet_amount=amount,
            countdown_seconds=countdown_secs,
            joker_card=joker,
            live_round=live_round,
        )

        transaction.on_commit(lambda: LiveRoundService._notify_manager_live('ANDHRA_BHAR', event_type='bet_placed'))

        state = live_round.get_timer_state(now=now)
        return {
            "gameId": game_round.game_id,
            "roundId": live_round.round_id,
            "status": game_round.game_status,
            "countdown": state['declaration_remaining_seconds'],
            "bettingCountdown": state['betting_remaining_seconds'],
            "declarationCountdown": state['declaration_remaining_seconds'],
            "roundCountdown": state['round_remaining_seconds'],
            "bettingOpen": state['betting_open'],
            "selection": game_round.selected_side,
            "betAmount": float(game_round.bet_amount),
            "walletBalance": float(wallet.available_coins),
            "jokerCard": game_round.joker_card,
        }

    @classmethod
    @transaction.atomic
    def update_bet(
        cls,
        user,
        game_id: str,
        selection: str,
        bet_amount: Any,
    ) -> Dict[str, Any]:
        """Update selection and/or bet amount while the 20s betting window is open."""
        clean_selection = (selection or '').strip().upper()
        if clean_selection not in [c[0] for c in AndhraBharSelection.choices]:
            raise ValidationException(message="Invalid selection. Please choose either 'ANDHRA' or 'BHAR'.")

        try:
            amount = Decimal(str(bet_amount))
        except Exception:
            raise ValidationException(message="Please set a valid bet amount.")

        if amount < MIN_BET_AMOUNT:
            raise ValidationException(message=f"Minimum bet amount is ₹{MIN_BET_AMOUNT}.")

        from apps.games.services.game_config_guard import GameConfigGuard
        GameConfigGuard.validate_game_bet('andar-bahar', amount)

        game_round = AndhraBharRepository.get_by_game_id(game_id, lock=True)
        if not game_round:
            raise EntityNotFoundException(message=f"Game round '{game_id}' not found.")
        if game_round.user_id != user.id:
            raise PermissionDeniedException(message="This game round belongs to another player.")
        if game_round.game_status != GameRoundStatus.STARTED:
            raise ValidationException(message="This game round is already settled.")

        now = timezone.now()
        lr = game_round.live_round
        if not lr or lr.status != LiveGameRound.Status.BETTING_OPEN or now >= lr.betting_closes_at:
            raise ValidationException(message="Betting window for this round has closed; bet can no longer be changed.")

        diff = amount - game_round.bet_amount
        if diff > Decimal('0.00'):
            wallet, _tx = WalletService.debit_coins(
                user=user,
                amount=diff,
                category=WalletTransaction.Category.GAME_BET,
                reference_id=f"AB-{game_round.game_id}",
                description=f"Andhra Bhar Bet Updated +{diff} on {clean_selection} (Game #{game_round.game_id})",
            )
        elif diff < Decimal('0.00'):
            wallet, _tx = WalletService.credit_coins(
                user=user,
                amount=-diff,
                category=WalletTransaction.Category.REFUND,
                reference_id=f"AB-{game_round.game_id}",
                description=f"Andhra Bhar Bet Adjusted {-diff} on {clean_selection} (Game #{game_round.game_id})",
            )
        else:
            wallet = WalletService.get_or_create_wallet(user)

        game_round.selected_side = clean_selection
        game_round.bet_amount = amount
        game_round.save(update_fields=['selected_side', 'bet_amount', 'updated_at'])

        transaction.on_commit(lambda: LiveRoundService._notify_manager_live('ANDHRA_BHAR'))

        state = lr.get_timer_state(now=now)
        return {
            "gameId": game_round.game_id,
            "roundId": lr.round_id,
            "status": game_round.game_status,
            "countdown": state['declaration_remaining_seconds'],
            "bettingCountdown": state['betting_remaining_seconds'],
            "declarationCountdown": state['declaration_remaining_seconds'],
            "roundCountdown": state['round_remaining_seconds'],
            "bettingOpen": state['betting_open'],
            "selection": game_round.selected_side,
            "betAmount": float(game_round.bet_amount),
            "walletBalance": float(wallet.available_coins),
            "jokerCard": game_round.joker_card,
        }

    @classmethod
    def get_game_status(cls, game_id: str, user=None) -> Dict[str, Any]:
        """Fetches live countdown and status for a game (shared round aware)."""
        game_round = AndhraBharRepository.get_by_game_id(game_id)
        if not game_round:
            raise EntityNotFoundException(message=f"Game round '{game_id}' not found.")
        cls._assert_caller_allowed(game_round, user)

        is_completed = (game_round.game_status == GameRoundStatus.COMPLETED)
        data = {
            "gameId": game_round.game_id,
            "remainingTime": game_round.remaining_time,
            "status": "COMPLETED" if is_completed else "RUNNING",
            "selection": game_round.selected_side,
            "betAmount": float(game_round.bet_amount),
            "jokerCard": game_round.joker_card,
        }
        if game_round.live_round_id:
            state = game_round.live_round.get_timer_state()
            data.update({
                "roundId": game_round.live_round.round_id,
                "phase": state['phase'],
                "bettingOpen": state['betting_open'],
                "bettingRemainingSeconds": state['betting_remaining_seconds'],
                "declarationRemainingSeconds": state['declaration_remaining_seconds'],
                "roundRemainingSeconds": state['round_remaining_seconds'],
                "winningSide": game_round.live_round.winning_side or None,
            })
        return data

    @classmethod
    @transaction.atomic
    def declare_result(cls, game_id: str, user=None) -> Dict[str, Any]:
        """Return (and if due, settle) the shared round outcome for this bet."""
        game_round = AndhraBharRepository.get_by_game_id(game_id, lock=True)
        if not game_round:
            raise EntityNotFoundException(message=f"Game round '{game_id}' not found.")
        cls._assert_caller_allowed(game_round, user)

        live_round = game_round.live_round

        # Legacy rounds (created before the shared cycle) keep the old path.
        if not live_round:
            return cls._declare_legacy(game_round, user)

        # Already settled?
        if game_round.game_status == GameRoundStatus.COMPLETED:
            wallet = WalletService.get_or_create_wallet(game_round.user)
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
                "walletBalance": float(wallet.available_coins),
            }

        now = timezone.now()
        if live_round.status == LiveGameRound.Status.COMPLETED and live_round.winning_side:
            winning_side = live_round.winning_side
        else:
            from apps.games.models import AdminRoundOverride
            override = AdminRoundOverride.objects.filter(
                game_type='ANDHRA_BHAR', round_id=game_round.game_id
            ).first()
            if override and override.admin_result:
                winning_side = override.admin_result
            elif now >= live_round.declaration_deadline or live_round.winning_side:
                # Auto-resolve by least total stake across the shared round.
                from ..models import AndhraBharGameRound
                totals, counts = {}, {}
                for b in AndhraBharGameRound.objects.filter(live_round=live_round, game_status='STARTED'):
                    side = (b.selected_side or '').upper()
                    totals[side] = totals.get(side, Decimal('0.00')) + Decimal(str(b.bet_amount or 0))
                    counts[side] = counts.get(side, 0) + 1
                winning_side = live_round.winning_side or LiveGameRound.pick_least_total_side(
                    totals, counts, game_type='ANDHRA_BHAR'
                )
            else:
                state = live_round.get_timer_state(now=now)
                return {
                    "gameId": game_round.game_id,
                    "selection": game_round.selected_side,
                    "result": "PENDING",
                    "status": "PENDING",
                    "betAmount": float(game_round.bet_amount),
                    "winAmount": 0.0,
                    "winningSide": live_round.winning_side or None,
                    "roundId": live_round.round_id,
                    "remainingTime": state['declaration_remaining_seconds'],
                    "declarationRemainingSeconds": state['declaration_remaining_seconds'],
                    "jokerCard": game_round.joker_card,
                }

        if not winning_side:
            # No bets at all -> cancel.
            LiveRoundService._cancel(live_round, 'No bets placed.')
            raise ValidationException(message="No bets were placed in this round.")

        cls.settle_live_round(live_round, winning_side, outcome_source='AUTO')
        game_round.refresh_from_db()
        wallet = WalletService.get_or_create_wallet(game_round.user)
        is_win = (game_round.selected_side == game_round.result)
        return {
            "gameId": game_round.game_id,
            "selection": game_round.selected_side,
            "result": game_round.result,
            "status": "WIN" if is_win else "LOSS",
            "betAmount": float(game_round.bet_amount),
            "winAmount": float(game_round.payout_amount),
            "winningSide": game_round.result,
            "roundId": live_round.round_id,
            "jokerCard": game_round.joker_card,
            "winningCard": game_round.winning_card,
            "andhraCards": game_round.andhra_cards,
            "bharCards": game_round.bhar_cards,
            "walletBalance": float(wallet.available_coins),
        }

    # ------------------------------------------------------------------
    # Legacy fallback (pre shared-round rows only)
    # ------------------------------------------------------------------
    @classmethod
    def _declare_legacy(cls, game_round, user=None) -> Dict[str, Any]:
        if game_round.game_status == GameRoundStatus.COMPLETED:
            wallet = WalletService.get_or_create_wallet(game_round.user)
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
                "walletBalance": float(wallet.available_coins),
            }

        from apps.games.services.result_control_service import GameResultControlService
        winning_side, _tag = GameResultControlService.resolve_round_outcome(
            game_type='ANDHRA_BHAR',
            round_id=game_round.game_id,
            user_selection=game_round.selected_side,
            all_sides=["ANDHRA", "BHAR"],
        )
        joker, andhra_cards, bhar_cards, winning_card = cls._build_deal(
            winning_side, game_round.joker_card
        )
        res = cls._settle_single_bet(
            game_round, winning_side, joker, andhra_cards, bhar_cards, winning_card
        )
        return {
            "gameId": game_round.game_id,
            "selection": game_round.selected_side,
            "result": winning_side,
            "status": "WIN" if res['is_win'] else "LOSS",
            "betAmount": float(game_round.bet_amount),
            "winAmount": float(res['payout']),
            "grossPayout": float(res['gross_payout']),
            "commissionDeducted": float(res['commission']),
            "winningSide": winning_side,
            "jokerCard": joker,
            "winningCard": winning_card,
            "andhraCards": andhra_cards,
            "bharCards": bhar_cards,
            "walletBalance": float(res['wallet'].available_coins),
        }
