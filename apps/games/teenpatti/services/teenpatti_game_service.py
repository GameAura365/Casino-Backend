"""
Enterprise Teen Patti Game Engine Service.
Handles room joining, initial betting, card dealing, Blind/Seen logic, Call (Chaal),
Raise, See Cards, Pack/Fold, Side Show, Show, Winner Determination, and Settlement.
"""
import uuid
from decimal import Decimal
from typing import Optional, Dict, Any
from django.db import transaction
from django.utils import timezone

from core.exceptions import ValidationException, EntityNotFoundException
from ..constants import (
    TeenPattiRoomStatus,
    TeenPattiRoundStatus,
    TeenPattiPlayerStatus,
    TeenPattiActionType,
    RequestStatus,
    DEFAULT_BOOT_AMOUNT,
    DEFAULT_MIN_BET,
    DEFAULT_MAX_BET,
)
from ..models import (
    TeenPattiRoom,
    TeenPattiRound,
    TeenPattiPlayer,
    TeenPattiPlayerHand,
    TeenPattiBet,
    TeenPattiPotTransaction,
    TeenPattiTurnHistory,
    TeenPattiShowRequest,
    TeenPattiSideShowRequest,
    TeenPattiGameResult,
    TeenPattiSettlementLog,
)
from ..repositories import TeenPattiRepository
from ..utils import (
    generate_shuffled_deck,
    evaluate_hand,
    compare_hands,
    encrypt_cards,
    decrypt_cards,
    TeenPattiRedisCache,
)
from .wallet_lock_service import TeenPattiWalletService


class TeenPattiGameService:
    """Core Teen Patti business logic."""

    @staticmethod
    def _advance_turn(round_obj: TeenPattiRound) -> Optional[int]:
        active_players = TeenPattiRepository.get_active_players(round_obj)
        if not active_players:
            return None
        seats = [p.seat_number for p in active_players]
        if round_obj.current_turn_seat not in seats:
            next_seat = seats[0]
        else:
            idx = seats.index(round_obj.current_turn_seat)
            next_seat = seats[(idx + 1) % len(seats)]
        round_obj.current_turn_seat = next_seat
        round_obj.save(update_fields=['current_turn_seat', 'updated_at'])
        return next_seat

    @staticmethod
    def _cache_state(round_obj: TeenPattiRound) -> None:
        TeenPattiRedisCache.set_round_state(
            round_obj.round_code,
            {
                'round_id': round_obj.id,
                'round_code': round_obj.round_code,
                'status': round_obj.status,
                'current_bet': str(round_obj.current_bet),
                'pot_amount': str(round_obj.pot_amount),
                'current_turn_seat': round_obj.current_turn_seat,
            },
        )

    @classmethod
    def _record_bet_and_pot(
        cls,
        round_obj: TeenPattiRound,
        player: TeenPattiPlayer,
        action_type: str,
        amount: Decimal,
        idempotency_key: Optional[str] = None,
    ) -> None:
        pot_before = round_obj.pot_amount
        pot_after = pot_before + amount

        round_obj.pot_amount = pot_after
        round_obj.save(update_fields=['pot_amount', 'updated_at'])

        player.total_bet += amount
        player.locked_amount += amount
        player.save(update_fields=['total_bet', 'locked_amount', 'updated_at'])

        TeenPattiBet.objects.create(
            round=round_obj,
            player=player,
            user=player.user,
            action_type=action_type,
            amount=amount,
            pot_after=pot_after,
            idempotency_key=TeenPattiRepository.scope_idempotency_key(
                idempotency_key, user=player.user, round_id=round_obj.id
            ),
        )
        TeenPattiPotTransaction.objects.create(
            round=round_obj,
            user=player.user,
            amount=amount,
            transaction_type=action_type,
            pot_before=pot_before,
            pot_after=pot_after,
        )
        turn_count = round_obj.turn_history.count() + 1
        TeenPattiTurnHistory.objects.create(
            round=round_obj,
            player=player,
            user=player.user,
            action=action_type,
            amount=amount,
            turn_order=turn_count,
        )

    @classmethod
    def _finalize_winner(cls, round_obj: TeenPattiRound, winner_player: TeenPattiPlayer, winning_hand_label: str) -> dict:
        all_players = list(TeenPattiPlayer.objects.filter(round=round_obj).select_related('user'))
        ref_id = f"TP-SETTLE-{round_obj.round_code}"
        dist = TeenPattiWalletService.settle_round_wallets(
            winner_player=winner_player,
            all_players=all_players,
            pot_amount=round_obj.pot_amount,
            reference_id=ref_id,
            description=f"Teen Patti Win ({winning_hand_label}) - Round {round_obj.round_code}",
        )

        winner_player.status = TeenPattiPlayerStatus.WON
        winner_player.save(update_fields=['status', 'updated_at'])

        round_obj.status = TeenPattiRoundStatus.COMPLETED
        round_obj.winner_user = winner_player.user
        round_obj.winning_hand_name = winning_hand_label
        round_obj.completed_at = timezone.now()
        round_obj.save(update_fields=['status', 'winner_user', 'winning_hand_name', 'completed_at', 'updated_at'])

        round_obj.room.status = TeenPattiRoomStatus.OPEN
        round_obj.room.save(update_fields=['status', 'updated_at'])

        TeenPattiGameResult.objects.create(
            round=round_obj,
            winner=winner_player.user,
            winning_hand=winning_hand_label,
            pot_amount=round_obj.pot_amount,
            commission_deducted=dist['commission_amount'],
            net_payout=dist['net_user_payout'],
        )

        for p in all_players:
            is_w = (p.id == winner_player.id)
            TeenPattiSettlementLog.objects.create(
                round=round_obj,
                user=p.user,
                outcome='WIN' if is_w else 'LOSS',
                locked_before=p.locked_amount,
                payout=dist['net_user_payout'] if is_w else Decimal('0.00'),
                commission=dist['commission_amount'] if is_w else Decimal('0.00'),
            )

        TeenPattiRepository.log_audit(
            action='ROUND_SETTLED',
            user=winner_player.user,
            round_obj=round_obj,
            details={
                'winner': winner_player.user.username,
                'winning_hand': winning_hand_label,
                'pot_amount': float(round_obj.pot_amount),
                'commission_deducted': float(dist['commission_amount']),
                'net_payout': float(dist['net_user_payout']),
            },
        )
        TeenPattiRedisCache.clear_round_state(round_obj.round_code)

        return {
            'round_id': round_obj.id,
            'round_code': round_obj.round_code,
            'winner_user_id': winner_player.user_id,
            'winner_username': winner_player.user.username,
            'winning_hand': winning_hand_label,
            'pot_amount': float(round_obj.pot_amount),
            'commission_deducted': float(dist['commission_amount']),
            'net_payout': float(dist['net_user_payout']),
            'wallet_balance': float(dist['user_wallet'].available_coins),
        }

    @classmethod
    def _cancel_betting_round_with_refund(cls, round_obj: TeenPattiRound, ip_address: str = None) -> None:
        """Cancel a dealt round and return every player's locked stake atomically."""
        TeenPattiPlayerHand.objects.filter(player__round=round_obj).delete()
        players = list(TeenPattiPlayer.objects.select_for_update().filter(round=round_obj))
        for player in players:
            locked_amount = Decimal(str(player.locked_amount or 0))
            if locked_amount > Decimal('0.00'):
                TeenPattiWalletService.refund_locked_funds(
                    user=player.user,
                    amount=locked_amount,
                    reference_id=f"TP-CANCEL-{round_obj.round_code}",
                    description=f"Teen Patti round cancelled, stake refunded ({round_obj.round_code})",
                )
            player.locked_amount = Decimal('0.00')
            player.total_bet = Decimal('0.00')
            player.is_seen = False
            player.status = TeenPattiPlayerStatus.ACTIVE
            player.round = None
            player.save(update_fields=[
                'locked_amount', 'total_bet', 'is_seen', 'status', 'round', 'updated_at'
            ])

        round_obj.status = TeenPattiRoundStatus.CANCELLED
        round_obj.save(update_fields=['status', 'updated_at'])
        TeenPattiRedisCache.clear_round_state(round_obj.round_code)
        TeenPattiRepository.log_audit(
            action='ROUND_CANCELLED',
            round_obj=round_obj,
            details={'refunded_players': len(players)},
            ip_address=ip_address,
        )

    # ------------------------------------------------------------------
    # Public API Operations
    # ------------------------------------------------------------------

    @classmethod
    @transaction.atomic
    def join_room(cls, user, room_id: Optional[int] = None, ip_address: str = None) -> dict:
        if room_id:
            room = TeenPattiRepository.get_room(room_id=room_id, lock=True)
            if not room:
                raise EntityNotFoundException(message="Teen Patti room not found.")
        else:
            room = TeenPattiRoom.objects.select_for_update().filter(status=TeenPattiRoomStatus.OPEN).first()
            if not room:
                room = TeenPattiRoom.objects.create(
                    room_code=f"TP-ROOM-{uuid.uuid4().hex[:6].upper()}",
                    name='Teen Patti VIP Table',
                    boot_amount=DEFAULT_BOOT_AMOUNT,
                    min_bet=DEFAULT_MIN_BET,
                    max_bet=DEFAULT_MAX_BET,
                    status=TeenPattiRoomStatus.OPEN,
                )

        if room.status == TeenPattiRoomStatus.CLOSED:
            raise ValidationException(message="This Teen Patti room is closed.")

        # Check active waiting/lobby players in room
        existing = TeenPattiPlayer.objects.filter(room=room, round__isnull=True, user=user).first()
        if existing:
            if room_id is not None:
                raise ValidationException(message="You are already participating in this room.")
            return {
                'room_id': room.id,
                'room_code': room.room_code,
                'room_name': room.name,
                'status': room.status,
                'seat_number': existing.seat_number,
                'boot_amount': float(room.boot_amount),
                'min_bet': float(room.min_bet),
                'max_bet': float(room.max_bet),
                'joined_at': existing.joined_at.isoformat(),
            }

        current_lobby_players = TeenPattiPlayer.objects.filter(room=room, round__isnull=True).count()
        if current_lobby_players >= room.max_players:
            raise ValidationException(message="Room is currently full.")

        taken_seats = set(
            TeenPattiPlayer.objects.filter(room=room, round__isnull=True).values_list('seat_number', flat=True)
        )
        next_seat = next(s for s in range(1, room.max_players + 1) if s not in taken_seats)

        player = TeenPattiPlayer.objects.create(
            room=room,
            round=None,
            user=user,
            seat_number=next_seat,
            status=TeenPattiPlayerStatus.ACTIVE,
            is_seen=False,
        )

        TeenPattiRepository.log_audit(
            action='JOIN_ROOM',
            user=user,
            details={'room_id': room.id, 'room_code': room.room_code, 'seat_number': next_seat},
            ip_address=ip_address,
        )

        return {
            'room_id': room.id,
            'room_code': room.room_code,
            'room_name': room.name,
            'status': room.status,
            'seat_number': player.seat_number,
            'boot_amount': float(room.boot_amount),
            'min_bet': float(room.min_bet),
            'max_bet': float(room.max_bet),
            'joined_at': player.joined_at.isoformat(),
        }

    @classmethod
    @transaction.atomic
    def place_bet(
        cls,
        user,
        room_id: int,
        amount: Decimal,
        round_id: Optional[int] = None,
        idempotency_key: Optional[str] = None,
        ip_address: str = None,
    ) -> dict:
        dup = TeenPattiRepository.check_idempotency(idempotency_key, user=user, round_id=round_id)
        if dup:
            return {'duplicate': True, 'bet_id': dup.id, 'amount': float(dup.amount), 'pot_after': float(dup.pot_after)}

        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationException(message="Bet amount must be greater than 0.")

        room = TeenPattiRepository.get_room(room_id=room_id, lock=True)
        if not room or room.status == TeenPattiRoomStatus.CLOSED:
            raise ValidationException(message="Room is not active.")
        if amount < room.min_bet or amount > room.max_bet:
            raise ValidationException(message=f"Bet must be between {room.min_bet} and {room.max_bet}.")

        round_obj = (
            TeenPattiRepository.get_round(round_id=round_id, lock=True)
            if round_id
            else TeenPattiRepository.get_active_round_for_room(room, lock=True)
        )
        if not round_id and round_obj and round_obj.status == TeenPattiRoundStatus.BETTING:
            # Start a fresh round when UI initiates a new boot bet without round_id.
            # The old dealt round's locked stakes must be refunded first.
            cls._cancel_betting_round_with_refund(round_obj, ip_address=ip_address)
            round_obj = None
        if not round_obj:
            round_count = room.rounds.count() + 1
            round_obj = TeenPattiRound.objects.create(
                round_code=f"TPR-{room.id}-{round_count}-{uuid.uuid4().hex[:4].upper()}",
                room=room,
                round_number=round_count,
                status=TeenPattiRoundStatus.WAITING,
                current_bet=amount,
                pot_amount=Decimal('0.00'),
            )

        player = TeenPattiPlayer.objects.filter(round=round_obj, user=user).first()
        if not player:
            lobby_player = TeenPattiPlayer.objects.filter(room=room, round__isnull=True, user=user).first()
            seat = lobby_player.seat_number if lobby_player else (TeenPattiPlayer.objects.filter(round=round_obj).count() + 1)
            player = TeenPattiPlayer.objects.create(
                room=room,
                round=round_obj,
                user=user,
                seat_number=seat,
                status=TeenPattiPlayerStatus.ACTIVE,
                is_seen=False,
            )

        wallet = TeenPattiWalletService.lock_bet_funds(
            user=user,
            amount=amount,
            reference_id=f"TP-BET-{round_obj.round_code}",
            description=f"Teen Patti Initial Bet - {round_obj.round_code}",
        )
        cls._record_bet_and_pot(round_obj, player, TeenPattiActionType.BET, amount, idempotency_key=idempotency_key)

        if amount > round_obj.current_bet:
            round_obj.current_bet = amount
            round_obj.save(update_fields=['current_bet', 'updated_at'])

        cls._cache_state(round_obj)
        TeenPattiRepository.log_audit(
            action='PLACE_BET',
            user=user,
            round_obj=round_obj,
            details={'amount': float(amount), 'pot_after': float(round_obj.pot_amount)},
            ip_address=ip_address,
        )

        return {
            'round_id': round_obj.id,
            'round_code': round_obj.round_code,
            'pot_amount': float(round_obj.pot_amount),
            'current_bet': float(round_obj.current_bet),
            'wallet_balance': float(wallet.available_coins),
            'locked_balance': float(wallet.locked_coins),
        }

    @classmethod
    @transaction.atomic
    def deal_cards(cls, user, room_id: int, allow_bots: bool = False, ip_address: str = None) -> dict:
        room = TeenPattiRepository.get_room(room_id=room_id, lock=True)
        if not room:
            raise EntityNotFoundException(message="Room not found.")

        round_obj = TeenPattiRepository.get_active_round_for_room(room, lock=True)
        if not round_obj:
            round_count = room.rounds.count() + 1
            round_obj = TeenPattiRound.objects.create(
                round_code=f"TPR-{room.id}-{round_count}-{uuid.uuid4().hex[:4].upper()}",
                room=room,
                round_number=round_count,
                status=TeenPattiRoundStatus.WAITING,
                current_bet=room.boot_amount,
            )

        if round_obj.status == TeenPattiRoundStatus.BETTING and TeenPattiPlayerHand.objects.filter(player__round=round_obj).exists():
            raise ValidationException(message="Cards have already been dealt for this round.")

        # Attach lobby players into this round if not already attached
        lobby_players = list(TeenPattiPlayer.objects.filter(room=room, round__isnull=True).order_by('seat_number'))
        for lp in lobby_players:
            if not TeenPattiPlayer.objects.filter(round=round_obj, user=lp.user).exists():
                lp.round = round_obj
                lp.save(update_fields=['round', 'updated_at'])

        active_players = TeenPattiRepository.get_active_players(round_obj, lock=True)
        min_required = 1 if allow_bots else 2
        if len(active_players) < min_required:
            raise ValidationException(message="At least 2 players are required to deal Teen Patti.")

        # Reset blind_rounds for all players at start of new round
        for p in active_players:
            p.blind_rounds = 0
            p.is_seen = False
            p.status = TeenPattiPlayerStatus.ACTIVE
            p.save(update_fields=['blind_rounds', 'is_seen', 'status', 'updated_at'])

        deck = generate_shuffled_deck()
        for p in active_players:
            cards = [deck.pop(), deck.pop(), deck.pop()]
            rank_int, tie_tuple, label = evaluate_hand(cards)
            enc = encrypt_cards(cards)
            TeenPattiPlayerHand.objects.update_or_create(
                player=p,
                defaults={
                    'encrypted_cards': enc,
                    'hand_rank': rank_int,
                    'hand_strength': ','.join(str(x) for x in tie_tuple),
                    'hand_label': label,
                },
            )

        round_obj.status = TeenPattiRoundStatus.BETTING
        round_obj.started_at = timezone.now()
        round_obj.current_turn_seat = active_players[0].seat_number
        round_obj.save(update_fields=['status', 'started_at', 'current_turn_seat', 'updated_at'])

        room.status = TeenPattiRoomStatus.IN_GAME
        room.save(update_fields=['status', 'updated_at'])

        cls._cache_state(round_obj)
        TeenPattiRepository.log_audit(
            action='DEAL_CARDS',
            user=user,
            round_obj=round_obj,
            details={'players_count': len(active_players), 'first_turn_seat': round_obj.current_turn_seat},
            ip_address=ip_address,
        )

        return {
            'round_id': round_obj.id,
            'round_code': round_obj.round_code,
            'status': round_obj.status,
            'current_bet': float(round_obj.current_bet),
            'pot_amount': float(round_obj.pot_amount),
            'current_turn_seat': round_obj.current_turn_seat,
            'players': [
                {
                    'player_id': p.id,
                    'username': p.user.username,
                    'seat_number': p.seat_number,
                    'is_seen': p.is_seen,
                    'status': p.status,
                }
                for p in active_players
            ],
        }

    @classmethod
    @transaction.atomic
    def see_cards(cls, user, round_id: int, ip_address: str = None) -> dict:
        round_obj = TeenPattiRepository.get_round(round_id=round_id, lock=True)
        if not round_obj:
            raise EntityNotFoundException(message="Game round not found.")

        player = TeenPattiPlayer.objects.select_for_update().filter(round=round_obj, user=user).first()
        if not player:
            raise EntityNotFoundException(message="Player not found in this round.")

        hand = TeenPattiPlayerHand.objects.filter(player=player).first()
        if not hand:
            raise ValidationException(message="Cards have not been dealt yet.")

        cards = decrypt_cards(hand.encrypted_cards)
        if not player.is_seen:
            player.is_seen = True
            player.blind_rounds = 0
            player.save(update_fields=['is_seen', 'blind_rounds', 'updated_at'])

        TeenPattiRepository.log_audit(
            action='SEE_CARDS',
            user=user,
            round_obj=round_obj,
            details={'player_id': player.id, 'hand_label': hand.hand_label},
            ip_address=ip_address,
        )

        return {
            'round_id': round_obj.id,
            'is_seen': True,
            'cards': cards,
            'hand_label': hand.hand_label,
            'next_call_amount': float(round_obj.current_bet * 2),
        }

    @classmethod
    @transaction.atomic
    def call_chaal(cls, user, round_id: int, idempotency_key: Optional[str] = None, ip_address: str = None) -> dict:
        round_obj = TeenPattiRepository.get_round(round_id=round_id, lock=True)
        if not round_obj or round_obj.status != TeenPattiRoundStatus.BETTING:
            raise ValidationException(message="Round is not active for betting.")

        player = TeenPattiPlayer.objects.select_for_update().filter(round=round_obj, user=user, status=TeenPattiPlayerStatus.ACTIVE).first()
        if not player:
            raise ValidationException(message="Active player not found in this round.")
        if round_obj.current_turn_seat != player.seat_number:
            raise ValidationException(message="It is not your turn.")
        dup = TeenPattiRepository.check_idempotency(idempotency_key, user=user, round_id=round_obj.id)
        if dup:
            return {'duplicate': True, 'bet_id': dup.id, 'amount': float(dup.amount), 'pot_after': float(dup.pot_after)}

        # Blind = 1x current_bet, Seen = 2x current_bet
        call_amount = (round_obj.current_bet * Decimal('2')) if player.is_seen else round_obj.current_bet

        # Track blind rounds for non-seen players
        if not player.is_seen:
            player.blind_rounds += 1
            player.save(update_fields=['blind_rounds', 'updated_at'])
            # Force see cards after 3 blind rounds
            if player.blind_rounds >= 3:
                player.is_seen = True
                player.blind_rounds = 0
                player.save(update_fields=['is_seen', 'blind_rounds', 'updated_at'])
                hand = TeenPattiPlayerHand.objects.filter(player=player).first()
                cards = decrypt_cards(hand.encrypted_cards) if hand else []
                hand_label = hand.hand_label if hand else ''
                forced_see = True
            else:
                forced_see = False
        else:
            forced_see = False

        wallet = TeenPattiWalletService.lock_bet_funds(
            user=user,
            amount=call_amount,
            reference_id=f"TP-CALL-{round_obj.round_code}",
            description=f"Teen Patti Call ({'Seen' if player.is_seen else 'Blind'}) - {round_obj.round_code}",
        )
        cls._record_bet_and_pot(round_obj, player, TeenPattiActionType.CALL, call_amount, idempotency_key=idempotency_key)
        next_seat = cls._advance_turn(round_obj)
        cls._cache_state(round_obj)

        TeenPattiRepository.log_audit(
            action='CALL_CHAAL',
            user=user,
            round_obj=round_obj,
            details={'call_amount': float(call_amount), 'is_seen': player.is_seen, 'pot_after': float(round_obj.pot_amount)},
            ip_address=ip_address,
        )

        return {
            'round_id': round_obj.id,
            'action': 'CALL',
            'is_seen': player.is_seen,
            'call_amount': float(call_amount),
            'pot_amount': float(round_obj.pot_amount),
            'current_bet': float(round_obj.current_bet),
            'next_turn_seat': next_seat,
            'wallet_balance': float(wallet.available_coins),
            'locked_balance': float(wallet.locked_coins),
            'forced_see': forced_see,
            'cards': cards if forced_see else None,
            'hand_label': hand_label if forced_see else None,
        }

    @classmethod
    @transaction.atomic
    def raise_bet(
        cls,
        user,
        round_id: int,
        raise_amount: Decimal,
        idempotency_key: Optional[str] = None,
        ip_address: str = None,
    ) -> dict:
        raise_amount = Decimal(str(raise_amount))
        round_obj = TeenPattiRepository.get_round(round_id=round_id, lock=True)
        if not round_obj or round_obj.status != TeenPattiRoundStatus.BETTING:
            raise ValidationException(message="Round is not active for betting.")

        player = TeenPattiPlayer.objects.select_for_update().filter(round=round_obj, user=user, status=TeenPattiPlayerStatus.ACTIVE).first()
        if not player:
            raise ValidationException(message="Active player not found in this round.")
        if round_obj.current_turn_seat != player.seat_number:
            raise ValidationException(message="It is not your turn.")
        dup = TeenPattiRepository.check_idempotency(idempotency_key, user=user, round_id=round_obj.id)
        if dup:
            return {'duplicate': True, 'bet_id': dup.id, 'amount': float(dup.amount), 'pot_after': float(dup.pot_after)}

        min_required = (round_obj.current_bet * Decimal('2')) if player.is_seen else round_obj.current_bet
        if raise_amount <= min_required:
            raise ValidationException(
                message=f"Raise amount must be greater than {min_required} ({'Seen 2x' if player.is_seen else 'Blind 1x'})."
            )
        if raise_amount > round_obj.room.max_bet:
            raise ValidationException(message=f"Raise cannot exceed table max bet ({round_obj.room.max_bet}).")

        # Track blind rounds for non-seen players
        if not player.is_seen:
            player.blind_rounds += 1
            player.save(update_fields=['blind_rounds', 'updated_at'])
            # Force see cards after 3 blind rounds
            if player.blind_rounds >= 3:
                player.is_seen = True
                player.blind_rounds = 0
                player.save(update_fields=['is_seen', 'blind_rounds', 'updated_at'])
                hand = TeenPattiPlayerHand.objects.filter(player=player).first()
                cards = decrypt_cards(hand.encrypted_cards) if hand else []
                hand_label = hand.hand_label if hand else ''
                forced_see = True
            else:
                forced_see = False
        else:
            forced_see = False

        wallet = TeenPattiWalletService.lock_bet_funds(
            user=user,
            amount=raise_amount,
            reference_id=f"TP-RAISE-{round_obj.round_code}",
            description=f"Teen Patti Raise ({'Seen' if player.is_seen else 'Blind'}) - {round_obj.round_code}",
        )

        # Update table current_bet: if Seen raised X, Blind base bet is X/2; if Blind raised X, base bet is X
        new_base_bet = (raise_amount / Decimal('2')) if player.is_seen else raise_amount
        round_obj.current_bet = new_base_bet
        round_obj.save(update_fields=['current_bet', 'updated_at'])

        cls._record_bet_and_pot(round_obj, player, TeenPattiActionType.RAISE, raise_amount, idempotency_key=idempotency_key)
        next_seat = cls._advance_turn(round_obj)
        cls._cache_state(round_obj)

        TeenPattiRepository.log_audit(
            action='RAISE_BET',
            user=user,
            round_obj=round_obj,
            details={'raise_amount': float(raise_amount), 'new_current_bet': float(new_base_bet), 'pot_after': float(round_obj.pot_amount)},
            ip_address=ip_address,
        )

        return {
            'round_id': round_obj.id,
            'action': 'RAISE',
            'raise_amount': float(raise_amount),
            'current_bet': float(round_obj.current_bet),
            'pot_amount': float(round_obj.pot_amount),
            'next_turn_seat': next_seat,
            'wallet_balance': float(wallet.available_coins),
            'locked_balance': float(wallet.locked_coins),
            'forced_see': forced_see,
            'cards': cards if forced_see else None,
            'hand_label': hand_label if forced_see else None,
        }

    @classmethod
    @transaction.atomic
    def pack_fold(cls, user, round_id: int, ip_address: str = None) -> dict:
        round_obj = TeenPattiRepository.get_round(round_id=round_id, lock=True)
        if not round_obj or round_obj.status != TeenPattiRoundStatus.BETTING:
            raise ValidationException(message="Round is not active.")

        player = TeenPattiPlayer.objects.select_for_update().filter(round=round_obj, user=user, status=TeenPattiPlayerStatus.ACTIVE).first()
        if not player:
            raise ValidationException(message="Active player not found in this round.")

        was_my_turn = (round_obj.current_turn_seat == player.seat_number)
        
        # Track blind rounds for non-seen players who pack
        if not player.is_seen:
            player.blind_rounds += 1
            player.save(update_fields=['blind_rounds', 'updated_at'])
        
        player.status = TeenPattiPlayerStatus.PACKED
        player.save(update_fields=['status', 'updated_at'])

        turn_count = round_obj.turn_history.count() + 1
        TeenPattiTurnHistory.objects.create(
            round=round_obj,
            player=player,
            user=user,
            action=TeenPattiActionType.PACK,
            amount=Decimal('0.00'),
            turn_order=turn_count,
        )
        TeenPattiRepository.log_audit(action='PACK_FOLD', user=user, round_obj=round_obj, ip_address=ip_address)

        remaining = TeenPattiRepository.get_active_players(round_obj, lock=True)
        if len(remaining) == 0:
            settlement = cls.settle_table_round(
                user=user,
                round_id=round_obj.id,
                is_win=False,
                win_amount=Decimal('0.00'),
                winning_hand='Packed',
                ip_address=ip_address,
            )
            return {'packed': True, 'round_completed': True, 'settlement': settlement}

        if len(remaining) == 1:
            winner = remaining[0]
            hand = TeenPattiPlayerHand.objects.filter(player=winner).first()
            label = hand.hand_label if hand else 'Last Player Standing'
            settlement = cls._finalize_winner(round_obj, winner, label)
            return {'packed': True, 'round_completed': True, 'settlement': settlement}

        if was_my_turn:
            cls._advance_turn(round_obj)
        cls._cache_state(round_obj)
        return {'packed': True, 'round_completed': False, 'current_turn_seat': round_obj.current_turn_seat}

    @classmethod
    @transaction.atomic
    def side_show(
        cls,
        user,
        round_id: int,
        action: str = 'REQUEST',
        target_user_id: Optional[int] = None,
        request_id: Optional[int] = None,
        ip_address: str = None,
    ) -> dict:
        round_obj = TeenPattiRepository.get_round(round_id=round_id, lock=True)
        if not round_obj or round_obj.status != TeenPattiRoundStatus.BETTING:
            raise ValidationException(message="Round is not active.")

        active_players = TeenPattiRepository.get_active_players(round_obj, lock=True)
        action_upper = (action or 'REQUEST').upper()

        if action_upper == 'REQUEST':
            if len(active_players) < 3:
                raise ValidationException(message="Side Show requires at least 3 active players.")

            requester = next((p for p in active_players if p.user_id == user.id), None)
            if not requester:
                raise ValidationException(message="You are not an active player in this round.")
            if round_obj.current_turn_seat != requester.seat_number:
                raise ValidationException(message="It is not your turn.")

            if target_user_id:
                target = next((p for p in active_players if p.user_id == int(target_user_id) and p.id != requester.id), None)
            else:
                idx = active_players.index(requester)
                target = active_players[(idx - 1) % len(active_players)]

            if not target:
                raise ValidationException(message="Target player for Side Show not found.")
            if not (requester.is_seen and target.is_seen):
                raise ValidationException(message="Both players must be Seen to perform a Side Show.")

            ss_req = TeenPattiSideShowRequest.objects.create(
                round=round_obj,
                requester=requester,
                target=target,
                status=RequestStatus.PENDING,
            )
            TeenPattiRepository.log_audit(
                action='SIDESHOW_REQUEST',
                user=user,
                round_obj=round_obj,
                details={'request_id': ss_req.id, 'target_user': target.user.username},
                ip_address=ip_address,
            )
            return {
                'request_id': ss_req.id,
                'status': ss_req.status,
                'requester': requester.user.username,
                'target': target.user.username,
            }

        # ACCEPT or REJECT
        ss_req = TeenPattiSideShowRequest.objects.select_for_update().filter(
            id=request_id, round=round_obj, status=RequestStatus.PENDING
        ).first()
        if not ss_req:
            raise EntityNotFoundException(message="Pending Side Show request not found.")
        if ss_req.target.user_id != user.id:
            raise ValidationException(message="Only the target player can accept or reject the Side Show.")

        if action_upper == 'REJECT':
            ss_req.status = RequestStatus.REJECTED
            ss_req.save(update_fields=['status', 'updated_at'])
            cls._advance_turn(round_obj)
            return {'request_id': ss_req.id, 'status': RequestStatus.REJECTED}

        # ACCEPT: Compare hands -> lower ranking hand packed automatically
        hand_req = TeenPattiPlayerHand.objects.get(player=ss_req.requester)
        hand_tgt = TeenPattiPlayerHand.objects.get(player=ss_req.target)
        cmp = compare_hands(decrypt_cards(hand_req.encrypted_cards), decrypt_cards(hand_tgt.encrypted_cards))

        if cmp >= 0:
            # Requester wins (or tie -> requester wins side show or target packs)
            winner_p, loser_p = ss_req.requester, ss_req.target
        else:
            winner_p, loser_p = ss_req.target, ss_req.requester

        loser_p.status = TeenPattiPlayerStatus.PACKED
        loser_p.save(update_fields=['status', 'updated_at'])

        ss_req.status = RequestStatus.ACCEPTED
        ss_req.winner = winner_p
        ss_req.save(update_fields=['status', 'winner', 'updated_at'])

        cls._advance_turn(round_obj)
        cls._cache_state(round_obj)

        return {
            'request_id': ss_req.id,
            'status': RequestStatus.ACCEPTED,
            'winner': winner_p.user.username,
            'packed_player': loser_p.user.username,
        }

    @classmethod
    @transaction.atomic
    def show_cards(cls, user, round_id: int, idempotency_key: Optional[str] = None, ip_address: str = None) -> dict:
        round_obj = TeenPattiRepository.get_round(round_id=round_id, lock=True)
        if not round_obj or round_obj.status != TeenPattiRoundStatus.BETTING:
            raise ValidationException(message="Round is not active.")

        active_players = TeenPattiRepository.get_active_players(round_obj, lock=True)
        if len(active_players) != 2:
            raise ValidationException(message="Show is only available when exactly 2 active players remain.")

        requester = next((p for p in active_players if p.user_id == user.id), None)
        if not requester:
            raise ValidationException(message="You are not an active player in this round.")
        if round_obj.current_turn_seat != requester.seat_number:
            raise ValidationException(message="It is not your turn.")

        opponent = next(p for p in active_players if p.id != requester.id)

        # Show fee = 2x current_bet if seen else 1x current_bet
        show_fee = (round_obj.current_bet * Decimal('2')) if requester.is_seen else round_obj.current_bet
        TeenPattiWalletService.lock_bet_funds(
            user=user,
            amount=show_fee,
            reference_id=f"TP-SHOW-{round_obj.round_code}",
            description=f"Teen Patti Show Fee - {round_obj.round_code}",
        )
        cls._record_bet_and_pot(round_obj, requester, TeenPattiActionType.SHOW, show_fee, idempotency_key=idempotency_key)

        hand_req = TeenPattiPlayerHand.objects.get(player=requester)
        hand_opp = TeenPattiPlayerHand.objects.get(player=opponent)
        cards_req = decrypt_cards(hand_req.encrypted_cards)
        cards_opp = decrypt_cards(hand_opp.encrypted_cards)

        cmp = compare_hands(cards_req, cards_opp)
        if cmp >= 0:
            winner_p, loser_p, win_label = requester, opponent, hand_req.hand_label
        else:
            winner_p, loser_p, win_label = opponent, requester, hand_opp.hand_label

        loser_p.status = TeenPattiPlayerStatus.SHOW_LOST
        loser_p.save(update_fields=['status', 'updated_at'])

        TeenPattiShowRequest.objects.create(
            round=round_obj,
            requester=requester,
            target=opponent,
            status=RequestStatus.COMPLETED,
            winner=winner_p,
        )

        settlement = cls._finalize_winner(round_obj, winner_p, win_label)
        settlement['hands'] = {
            requester.user.username: {'cards': cards_req, 'hand_label': hand_req.hand_label},
            opponent.user.username: {'cards': cards_opp, 'hand_label': hand_opp.hand_label},
        }
        return settlement

    @classmethod
    def get_game_state(cls, user, round_id: int) -> dict:
        round_obj = TeenPattiRepository.get_round(round_id=round_id)
        if not round_obj:
            raise EntityNotFoundException(message="Round not found.")

        players = list(TeenPattiPlayer.objects.filter(round=round_obj).select_related('user').order_by('seat_number'))
        my_player = next((p for p in players if p.user_id == user.id), None)
        my_cards = None
        if my_player and (my_player.is_seen or round_obj.status == TeenPattiRoundStatus.COMPLETED):
            hand = TeenPattiPlayerHand.objects.filter(player=my_player).first()
            if hand:
                my_cards = decrypt_cards(hand.encrypted_cards)

        return {
            'round_id': round_obj.id,
            'round_code': round_obj.round_code,
            'room_id': round_obj.room_id,
            'status': round_obj.status,
            'current_bet': float(round_obj.current_bet),
            'pot_amount': float(round_obj.pot_amount),
            'current_turn_seat': round_obj.current_turn_seat,
            'my_cards': my_cards,
            'players': [
                {
                    'player_id': p.id,
                    'user_id': p.user_id,
                    'username': p.user.username,
                    'seat_number': p.seat_number,
                    'status': p.status,
                    'is_seen': p.is_seen,
                    'total_bet': float(p.total_bet),
                }
                for p in players
            ],
        }

    @classmethod
    def get_result(cls, user, round_id: int) -> dict:
        round_obj = TeenPattiRepository.get_round(round_id=round_id)
        if not round_obj:
            raise EntityNotFoundException(message="Round not found.")
        res = TeenPattiGameResult.objects.filter(round=round_obj).select_related('winner').first()
        if not res:
            return {'round_id': round_obj.id, 'status': round_obj.status, 'settled': False}
        return {
            'round_id': round_obj.id,
            'round_code': round_obj.round_code,
            'settled': True,
            'winner_username': res.winner.username,
            'winning_hand': res.winning_hand,
            'pot_amount': float(res.pot_amount),
            'commission_deducted': float(res.commission_deducted),
            'net_payout': float(res.net_payout),
            'settled_at': res.settled_at.isoformat(),
        }

    @classmethod
    @transaction.atomic
    def settle_table_round(
        cls,
        user,
        round_id: int,
        is_win=None,          # legacy argument: deliberately ignored
        win_amount=None,      # legacy argument: deliberately ignored (arbitrary credit vector)
        winning_hand: str = 'Teen Patti Showdown',
        ip_address: str = None,
        room_id: Optional[int] = None,
    ) -> dict:
        """
        Settles a Teen Patti table round atomically.

        The winner and payout are ALWAYS derived from server-side state: stored
        hands/pot, or the server-controlled result pattern for single-player bot
        tables. Any client-supplied is_win / win_amount / winning_hand is ignored.
        """
        round_obj = TeenPattiRepository.get_round(round_id=round_id, lock=True)
        if not round_obj:
            raise EntityNotFoundException(message="Round not found.")
        if room_id is not None and str(room_id) != str(round_obj.room_id):
            raise ValidationException(message="Round does not belong to the specified room.")

        all_players = list(
            TeenPattiPlayer.objects.select_for_update()
            .filter(round=round_obj).select_related('user').order_by('seat_number')
        )
        caller_player = next((p for p in all_players if p.user_id == getattr(user, 'id', None)), None)
        is_admin = bool(
            getattr(user, 'is_admin_role', False)
            or getattr(user, 'is_staff', False)
            or getattr(user, 'is_superuser', False)
        )
        if not caller_player and not is_admin:
            raise EntityNotFoundException(message="Player not found in this round.")

        from apps.wallets.models import Wallet, WalletTransaction
        from apps.agents.commission_service import AgentCommissionService

        if round_obj.status == TeenPattiRoundStatus.COMPLETED:
            wallet = Wallet.objects.filter(user=caller_player.user if caller_player else user).first()
            return {
                'round_id': round_obj.id,
                'already_settled': True,
                'wallet_balance': float(wallet.available_coins) if wallet else 0.0,
                'locked_balance': float(wallet.locked_coins) if wallet else 0.0,
            }

        # --- Authoritative winner determination -----------------------------
        hands = list(
            TeenPattiPlayerHand.objects.filter(player__round=round_obj)
            .select_related('player', 'player__user')
        )
        eligible_hands = [h for h in hands if h.player.status != TeenPattiPlayerStatus.PACKED]
        winner_player = None
        authoritative_hand = None

        if len(eligible_hands) >= 2:
            best = eligible_hands[0]
            for hand in eligible_hands[1:]:
                if compare_hands(decrypt_cards(hand.encrypted_cards), decrypt_cards(best.encrypted_cards)) > 0:
                    best = hand
            winner_player = best.player
            authoritative_hand = best.hand_label or 'Teen Patti Showdown'
            settlement = cls._finalize_winner(round_obj, winner_player, authoritative_hand)
            settlement['is_win'] = bool(caller_player and caller_player.user_id == winner_player.user_id)
            return settlement

        # Single player against bots (or no dealt hands): the server-controlled
        # 10-round USER/BOT pattern (plus any admin override) decides the winner.
        from apps.games.services.result_control_service import GameResultControlService
        winning_side, _tag = GameResultControlService.resolve_round_outcome(
            game_type='TEENPATTI',
            round_id=str(round_obj.id),
            user_selection='USER',
            all_sides=['USER', 'BOT'],
        )
        all_folded = bool(all_players) and all(
            p.status == TeenPattiPlayerStatus.PACKED for p in all_players
        )
        # If every seated player folded, stored state says there is no winner.
        is_win = (winning_side == 'USER' and bool(caller_player) and not all_folded)
        if hands:
            authoritative_hand = hands[0].hand_label or 'Teen Patti Showdown'
        else:
            authoritative_hand = winning_hand or 'Teen Patti Showdown'

        player_to_settle = caller_player or next(
            (p for p in all_players if p.status != TeenPattiPlayerStatus.PACKED), None
        )
        if not player_to_settle:
            raise ValidationException(message="No active player to settle for this round.")

        settle_user = player_to_settle.user
        locked_amt = Decimal(str(player_to_settle.locked_amount or 0))
        stake_total = sum((Decimal(str(p.locked_amount or 0)) for p in all_players), Decimal('0.00'))
        gross_payout = min(Decimal(str(round_obj.pot_amount or 0)), stake_total) if is_win else Decimal('0.00')

        wallet, _ = Wallet.objects.get_or_create(user=settle_user)
        wallet = Wallet.objects.select_for_update().get(pk=wallet.pk)

        if locked_amt > Decimal('0.00'):
            deduct = min(wallet.locked_coins, locked_amt)
            locked_before = wallet.locked_coins
            wallet.locked_coins = locked_before - deduct
            wallet.save(update_fields=['locked_coins', 'updated_at'])
            WalletTransaction.objects.create(
                wallet=wallet,
                user=settle_user,
                transaction_type=WalletTransaction.TransactionType.UNLOCK if is_win else WalletTransaction.TransactionType.DEBIT,
                category=WalletTransaction.Category.GAME_BET,
                amount=deduct,
                available_balance_before=wallet.available_coins,
                available_balance_after=wallet.available_coins,
                locked_balance_before=locked_before,
                locked_balance_after=wallet.locked_coins,
                reference_id=f"TP-SETTLE-{round_obj.round_code}",
                description=f"Teen Patti {'Stake Unlocked' if is_win else 'Loss Settled'} ({round_obj.round_code})"[:255],
                performed_by=user,
            )

        net_payout = Decimal('0.00')
        commission_deducted = Decimal('0.00')
        if is_win and gross_payout > Decimal('0.00'):
            dist = AgentCommissionService.distribute_win_with_commission(
                user=settle_user,
                gross_payout=gross_payout,
                reference_id=f"TP-WIN-{round_obj.round_code}",
                description=f"Teen Patti Win ({authoritative_hand}) - {round_obj.round_code}",
                category=WalletTransaction.Category.GAME_WIN,
            )
            net_payout = dist['net_user_payout']
            commission_deducted = dist['commission_amount']
            wallet = dist['user_wallet']
            player_to_settle.status = TeenPattiPlayerStatus.WON
        else:
            player_to_settle.status = (
                TeenPattiPlayerStatus.PACKED
                if player_to_settle.status == TeenPattiPlayerStatus.PACKED
                else TeenPattiPlayerStatus.SHOW_LOST
            )
            lost_amt = locked_amt or Decimal('0.00')
            if lost_amt > Decimal('0.00'):
                AgentCommissionService.credit_admin_loss(
                    user=settle_user,
                    loss_amount=lost_amt,
                    reference_id=f"TP-LOSS-{round_obj.round_code}-{settle_user.id}",
                    description=f"Teen Patti Loss ({round_obj.round_code})",
                )

        player_to_settle.locked_amount = Decimal('0.00')
        player_to_settle.save(update_fields=['status', 'locked_amount', 'updated_at'])

        round_obj.status = TeenPattiRoundStatus.COMPLETED
        round_obj.winner_user = settle_user if is_win else None
        round_obj.winning_hand_name = authoritative_hand
        round_obj.completed_at = timezone.now()
        round_obj.save(update_fields=['status', 'winner_user', 'winning_hand_name', 'completed_at', 'updated_at'])

        round_obj.room.status = TeenPattiRoomStatus.OPEN
        round_obj.room.save(update_fields=['status', 'updated_at'])

        TeenPattiSettlementLog.objects.create(
            round=round_obj,
            user=settle_user,
            outcome='WIN' if is_win else 'LOSS',
            locked_before=locked_amt,
            payout=net_payout,
            commission=commission_deducted,
        )
        TeenPattiRepository.log_audit(
            action='TABLE_ROUND_SETTLED',
            user=user,
            round_obj=round_obj,
            details={
                'is_win': is_win,
                'gross_win': float(gross_payout),
                'commission_deducted': float(commission_deducted),
                'net_payout': float(net_payout),
                'outcome_source': 'SERVER',
            },
            ip_address=ip_address,
        )
        TeenPattiRedisCache.clear_round_state(round_obj.round_code)

        return {
            'round_id': round_obj.id,
            'round_code': round_obj.round_code,
            'is_win': is_win,
            'winning_hand': authoritative_hand,
            'net_payout': float(net_payout),
            'commission_deducted': float(commission_deducted),
            'wallet_balance': float(wallet.available_coins),
            'locked_balance': float(wallet.locked_coins),
        }

