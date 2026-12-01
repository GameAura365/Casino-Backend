"""
User Game Activity & Bet History Aggregation Service.
Aggregates gameplay records across Andhra Bhar, Dragon Tiger, and Room-based Game Sessions.
"""
from typing import Dict, Any, List
from django.utils import timezone


class GameActivityService:
    """Service layer to aggregate a player's complete game activity, stakes, wins, and losses."""

    @staticmethod
    def get_user_game_activity(
        user,
        game_filter: str = 'all',
        status_filter: str = 'all',
        limit: int = 100
    ) -> Dict[str, Any]:
        """
        Fetches unified game activity and summary totals for the given user.
        """
        records: List[Dict[str, Any]] = []

        # 1. Andhra Bhar Rounds
        try:
            from apps.games.andhra_bhar.models import AndhraBharGameRound
            ab_rounds = AndhraBharGameRound.objects.filter(user=user).order_by('-created_at')[:limit]
            for r in ab_rounds:
                coins_paid = float(r.bet_amount or 0)
                if r.result and r.game_status == 'COMPLETED':
                    if r.result == r.selected_side:
                        bet_status = 'WIN'
                        coins_won = float(r.payout_amount or 0)
                        coins_lost = 0.0
                    else:
                        bet_status = 'LOSS'
                        coins_won = 0.0
                        coins_lost = coins_paid
                elif r.game_status == 'CANCELLED':
                    bet_status = 'CANCELLED'
                    coins_won = 0.0
                    coins_lost = 0.0
                else:
                    bet_status = 'PENDING'
                    coins_won = 0.0
                    coins_lost = 0.0

                records.append({
                    'id': f'AB-{r.game_id}',
                    'game_key': 'andhra_bhar',
                    'game_name': 'Andhra Bhar',
                    'round_id': r.game_id,
                    'selection': r.selected_side,
                    'result': r.result or 'PENDING',
                    'coins_paid': round(coins_paid, 2),
                    'coins_won': round(coins_won, 2),
                    'coins_lost': round(coins_lost, 2),
                    'net_profit': round(coins_won - coins_paid, 2) if bet_status in ('WIN', 'LOSS') else 0.0,
                    'status': bet_status,
                    'played_at': r.created_at.isoformat() if r.created_at else timezone.now().isoformat(),
                    '_sort_ts': r.created_at or timezone.now(),
                })
        except Exception:
            pass

        # 2. Dragon Tiger Bets
        try:
            from apps.games.dragon_tiger.models import DragonTigerBet
            dt_bets = (
                DragonTigerBet.objects
                .filter(user=user)
                .select_related('round', 'round__room')
                .order_by('-created_at')[:limit]
            )
            for b in dt_bets:
                coins_paid = float(b.amount or 0)
                bet_status = (b.win_status or 'PENDING').upper()
                if bet_status == 'WIN':
                    coins_won = float(b.payout or 0)
                    coins_lost = 0.0
                elif bet_status == 'LOSS':
                    coins_won = 0.0
                    coins_lost = coins_paid
                else:
                    coins_won = 0.0
                    coins_lost = 0.0

                round_label = f"DT-{b.round.round_number}" if b.round else f"DT-{b.id}"
                round_result = b.round.result if (b.round and b.round.result) else 'PENDING'

                records.append({
                    'id': f'DT-{b.id}',
                    'game_key': 'dragon_tiger',
                    'game_name': 'Dragon Tiger',
                    'round_id': round_label,
                    'selection': b.selection,
                    'result': round_result,
                    'coins_paid': round(coins_paid, 2),
                    'coins_won': round(coins_won, 2),
                    'coins_lost': round(coins_lost, 2),
                    'net_profit': round(coins_won - coins_paid, 2) if bet_status in ('WIN', 'LOSS') else 0.0,
                    'status': bet_status,
                    'played_at': b.created_at.isoformat() if b.created_at else timezone.now().isoformat(),
                    '_sort_ts': b.created_at or timezone.now(),
                })
        except Exception:
            pass

        # 3. Room-Based Game Sessions (Teen Patti, Rummy, Lucky7, etc.)
        try:
            from apps.game_sessions.models import GameParticipant
            session_parts = (
                GameParticipant.objects
                .filter(user=user, is_bot=False)
                .select_related(
                    'session',
                    'session__game_room',
                    'session__game_room__game',
                    'session__room',
                    'session__room__game',
                )
                .order_by('-joined_at')[:limit]
            )
            for p in session_parts:
                raw_bet = p.coins_bet if (p.coins_bet and p.coins_bet > 0) else p.entry_coins
                coins_paid = float(raw_bet or 0)
                sess = p.session
                if p.is_winner:
                    bet_status = 'WIN'
                    coins_won = float(p.coins_won or 0)
                    coins_lost = 0.0
                elif sess and (sess.is_settled or sess.status in ('COMPLETED', 'FINISHED')):
                    bet_status = 'LOSS'
                    coins_won = 0.0
                    coins_lost = coins_paid
                elif sess and sess.status in ('CANCELLED', 'ABORTED'):
                    bet_status = 'CANCELLED'
                    coins_won = 0.0
                    coins_lost = 0.0
                else:
                    bet_status = 'PENDING'
                    coins_won = 0.0
                    coins_lost = 0.0

                game_title = sess.game_title if sess else 'Table Game'
                session_code = sess.session_code if sess else f'GS-{p.id}'
                result_label = 'Winner' if p.is_winner else (sess.status if sess else 'PENDING')

                records.append({
                    'id': f'GS-{p.id}',
                    'game_key': 'table_session',
                    'game_name': game_title,
                    'round_id': session_code,
                    'selection': f'Seat #{p.seat_number}',
                    'result': result_label,
                    'coins_paid': round(coins_paid, 2),
                    'coins_won': round(coins_won, 2),
                    'coins_lost': round(coins_lost, 2),
                    'net_profit': round(coins_won - coins_paid, 2) if bet_status in ('WIN', 'LOSS') else 0.0,
                    'status': bet_status,
                    'played_at': p.joined_at.isoformat() if p.joined_at else timezone.now().isoformat(),
                    '_sort_ts': p.joined_at or timezone.now(),
                })
        except Exception:
            pass

        # 4. Lucky 7 Dice Bets
        try:
            from apps.games.lucky_7.models import Lucky7Bet
            l7_bets = Lucky7Bet.objects.filter(user=user).order_by('-created_at')[:limit]
            for b in l7_bets:
                coins_paid = float(b.bet_amount or 0)
                bet_status = (b.win_status or 'PENDING').upper()
                if bet_status == 'WIN':
                    coins_won = float(b.payout or 0)
                    coins_lost = 0.0
                elif bet_status == 'LOSS':
                    coins_won = 0.0
                    coins_lost = coins_paid
                else:
                    coins_won = 0.0
                    coins_lost = 0.0

                result_str = f"{b.result} ({b.dice_1}+{b.dice_2}={b.total})" if b.total is not None else 'PENDING'
                records.append({
                    'id': f'L7-{b.bet_id}',
                    'game_key': 'lucky_7',
                    'game_name': 'Lucky 7',
                    'round_id': b.bet_id,
                    'selection': b.bet_type,
                    'result': result_str,
                    'coins_paid': round(coins_paid, 2),
                    'coins_won': round(coins_won, 2),
                    'coins_lost': round(coins_lost, 2),
                    'net_profit': round(coins_won - coins_paid, 2) if bet_status in ('WIN', 'LOSS') else 0.0,
                    'status': bet_status,
                    'played_at': b.created_at.isoformat() if b.created_at else timezone.now().isoformat(),
                    '_sort_ts': b.created_at or timezone.now(),
                })
        except Exception:
            pass

        # Sort newest first
        records.sort(key=lambda item: item['_sort_ts'], reverse=True)

        # Compute overall summary across all user games
        total_games_played = len(records)
        total_wins = sum(1 for r in records if r['status'] == 'WIN')
        total_losses = sum(1 for r in records if r['status'] == 'LOSS')
        total_pending = sum(1 for r in records if r['status'] == 'PENDING')
        total_coins_paid = round(sum(r['coins_paid'] for r in records), 2)
        total_coins_won = round(sum(r['coins_won'] for r in records), 2)
        total_coins_lost = round(sum(r['coins_lost'] for r in records), 2)
        net_profit_loss = round(total_coins_won - total_coins_paid, 2)

        summary = {
            'total_games_played': total_games_played,
            'total_wins': total_wins,
            'total_losses': total_losses,
            'total_pending': total_pending,
            'total_coins_paid': total_coins_paid,
            'total_coins_won': total_coins_won,
            'total_coins_lost': total_coins_lost,
            'net_profit_loss': net_profit_loss,
        }

        # Apply optional filters for the activity list
        filtered = records
        if game_filter and game_filter != 'all':
            filtered = [r for r in filtered if r['game_key'] == game_filter]
        if status_filter and status_filter != 'all':
            filtered = [r for r in filtered if r['status'] == status_filter.upper()]

        # Enrich WIN records with admin commission deducted (from Admin commission WalletTransactions)
        import re
        from apps.wallets.models import WalletTransaction
        commission_by_ref = {}
        try:
            comm_txs = WalletTransaction.objects.filter(
                performed_by=user,
                transaction_type=WalletTransaction.TransactionType.CREDIT,
                category=WalletTransaction.Category.ADMIN_ADJUSTMENT,
                description__icontains='win commission',
            ).order_by('-created_at')[:200]
            for ctx in comm_txs:
                ref = str(ctx.reference_id or '').strip()
                if not ref:
                    continue
                pct = 0.0
                m = re.search(r'([\d.]+)%\s+win\s+commission', ctx.description or '', re.IGNORECASE)
                if m:
                    try:
                        pct = float(m.group(1))
                    except ValueError:
                        pct = 0.0
                commission_by_ref[ref] = (round(float(ctx.amount or 0), 2), pct)
        except Exception:
            pass

        # Strip internal sort key and cap at limit
        clean_records = []
        for r in filtered[:limit]:
            item = dict(r)
            item.pop('_sort_ts', None)
            if item.get('status') == 'WIN':
                rid = str(item.get('round_id') or '').strip()
                comm_amt, comm_pct = commission_by_ref.get(rid, (0.0, 0.0))
                item['admin_commission'] = comm_amt
                item['commission_percentage'] = comm_pct
                item['gross_won'] = round(float(item.get('coins_won') or 0) + comm_amt, 2)
            else:
                item['admin_commission'] = 0.0
                item['commission_percentage'] = 0.0
                item['gross_won'] = 0.0
            clean_records.append(item)

        return {
            'summary': summary,
            'activities': clean_records,
        }

