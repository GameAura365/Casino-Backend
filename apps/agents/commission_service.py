"""
Agent Commission Distribution Service.
Handles deducting the managing agent's configured commission percentage from a
player's winning payout, crediting net winnings to the player's wallet, and
crediting the commission amount to the agent's wallet and total_commission_earned.
"""
from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction

from apps.accounts.models import UserProfile
from apps.agents.models import AgentProfile
from apps.wallets.models import Wallet, WalletTransaction


class AgentCommissionService:
    """Shared service for atomic winning payout & agent commission distribution."""

    @classmethod
    @transaction.atomic
    def distribute_win_with_commission(
        cls,
        user,
        gross_payout: Decimal,
        reference_id: str,
        description: str,
        category: str = WalletTransaction.Category.GAME_WIN,
    ) -> dict:
        """
        Deducts the managing agent's commission_percentage from gross_payout,
        credits net_user_payout to the player's wallet, and credits commission_amount
        to the managing agent's wallet + AgentProfile.total_commission_earned.
        """
        gross_payout = Decimal(str(gross_payout)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        user_wallet, _ = Wallet.objects.get_or_create(user=user)

        if gross_payout <= Decimal('0.00'):
            user_wallet = Wallet.objects.select_for_update().get(pk=user_wallet.pk)
            return {
                'gross_payout': Decimal('0.00'),
                'commission_percentage': Decimal('0.00'),
                'commission_amount': Decimal('0.00'),
                'net_user_payout': Decimal('0.00'),
                'agent_user': None,
                'user_wallet': user_wallet,
            }

        # Look up managing agent's configured commission rate (if player belongs to an agent)
        from django.contrib.auth import get_user_model
        from django.db.models import Q
        User = get_user_model()

        user_profile = (
            UserProfile.objects
            .select_related('agent')
            .filter(user=user)
            .first()
        )
        agent_user = user_profile.agent if (user_profile and user_profile.agent_id) else None
        agent_profile = None
        commission_percentage = Decimal('0.00')
        commission_amount = Decimal('0.00')

        if agent_user and agent_user.id != user.id:
            agent_profile = (
                AgentProfile.objects
                .filter(user=agent_user, is_active=True)
                .first()
            )
            if agent_profile and agent_profile.commission_percentage > Decimal('0.00'):
                commission_percentage = min(agent_profile.commission_percentage, Decimal('100.00'))
                commission_amount = (
                    gross_payout * commission_percentage / Decimal('100.00')
                ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        # Commission goes to Platform Admin (not Agent)
        admin_user = (
            User.objects
            .filter(is_active=True)
            .filter(Q(role='ADMIN') | Q(is_superuser=True))
            .order_by('id')
            .first()
        )
        if not admin_user or admin_user.id == user.id:
            commission_percentage = Decimal('0.00')
            commission_amount = Decimal('0.00')

        net_user_payout = gross_payout - commission_amount

        # Lock wallets in deterministic user_id order to prevent deadlocks
        if admin_user and commission_amount > Decimal('0.00'):
            Wallet.objects.get_or_create(user=admin_user)
            ids_sorted = sorted([user.id, admin_user.id])
            locked_wallets = {
                w.user_id: w
                for w in Wallet.objects.select_for_update().filter(user_id__in=ids_sorted).order_by('user_id')
            }
            user_wallet = locked_wallets[user.id]
            admin_wallet = locked_wallets[admin_user.id]
        else:
            user_wallet = Wallet.objects.select_for_update().get(pk=user_wallet.pk)
            admin_wallet = None

        # 1. Credit net winnings to player's wallet
        if net_user_payout > Decimal('0.00'):
            u_avail_before = user_wallet.available_coins
            u_locked = user_wallet.locked_coins
            user_wallet.available_coins += net_user_payout
            user_wallet.save(update_fields=['available_coins', 'updated_at'])

            user_desc = (
                f"{description} (After {commission_percentage}% platform commission: -{commission_amount})"
                if commission_amount > Decimal('0.00')
                else description
            )
            WalletTransaction.objects.create(
                wallet=user_wallet,
                user=user,
                transaction_type=WalletTransaction.TransactionType.CREDIT,
                category=category,
                amount=net_user_payout,
                available_balance_before=u_avail_before,
                available_balance_after=user_wallet.available_coins,
                locked_balance_before=u_locked,
                locked_balance_after=u_locked,
                reference_id=str(reference_id),
                description=user_desc[:255],
                performed_by=user,
            )

        # 2. Credit commission to Platform Admin's wallet (NOT Agent)
        if admin_wallet and admin_user and commission_amount > Decimal('0.00'):
            a_avail_before = admin_wallet.available_coins
            a_locked = admin_wallet.locked_coins
            admin_wallet.available_coins += commission_amount
            admin_wallet.save(update_fields=['available_coins', 'updated_at'])

            WalletTransaction.objects.create(
                wallet=admin_wallet,
                user=admin_user,
                transaction_type=WalletTransaction.TransactionType.CREDIT,
                category=WalletTransaction.Category.ADMIN_ADJUSTMENT,
                amount=commission_amount,
                available_balance_before=a_avail_before,
                available_balance_after=admin_wallet.available_coins,
                locked_balance_before=a_locked,
                locked_balance_after=a_locked,
                reference_id=str(reference_id),
                description=f"Admin {commission_percentage}% win commission from {user.username} ({reference_id})"[:255],
                performed_by=user,
            )

        return {
            'gross_payout': gross_payout,
            'commission_percentage': commission_percentage,
            'commission_amount': commission_amount,
            'net_user_payout': net_user_payout,
            'agent_user': agent_user,
            'admin_user': admin_user,
            'user_wallet': user_wallet,
        }

    @classmethod
    @transaction.atomic
    def credit_admin_loss(
        cls,
        user,
        loss_amount: Decimal,
        reference_id: str,
        description: str,
    ) -> None:
        """
        Idempotently credits lost player coins to Platform Admin's wallet.
        """
        loss_amount = Decimal(str(loss_amount or 0)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if loss_amount <= Decimal('0.00'):
            return

        from django.contrib.auth import get_user_model
        from django.db.models import Q
        User = get_user_model()

        admin_user = (
            User.objects
            .filter(is_active=True)
            .filter(Q(role='ADMIN') | Q(is_superuser=True))
            .order_by('id')
            .first()
        )
        if not admin_user or admin_user.id == user.id:
            return

        loss_ref = f"LOSS-{reference_id}"[:100]
        if WalletTransaction.objects.filter(user=admin_user, reference_id=loss_ref).exists():
            return

        admin_wallet, _ = Wallet.objects.get_or_create(user=admin_user)
        admin_wallet = Wallet.objects.select_for_update().get(pk=admin_wallet.pk)
        a_avail_before = admin_wallet.available_coins
        a_locked = admin_wallet.locked_coins
        admin_wallet.available_coins += loss_amount
        admin_wallet.save(update_fields=['available_coins', 'updated_at'])

        WalletTransaction.objects.create(
            wallet=admin_wallet,
            user=admin_user,
            transaction_type=WalletTransaction.TransactionType.CREDIT,
            category=WalletTransaction.Category.ADMIN_ADJUSTMENT,
            amount=loss_amount,
            available_balance_before=a_avail_before,
            available_balance_after=admin_wallet.available_coins,
            locked_balance_before=a_locked,
            locked_balance_after=a_locked,
            reference_id=loss_ref,
            description=f"Admin game loss revenue from {user.username} ({description})"[:255],
            performed_by=user,
        )

    @staticmethod
    def _resolve_game_name(reference_id: str, description: str) -> str:
        ref = (reference_id or '').upper()
        desc = (description or '').upper()
        if ref.startswith('AB-') or 'ANDAR' in desc or 'ANDHRA' in desc:
            return 'Andar Bahar'
        if ref.startswith('DT-') or 'DRAGON' in desc:
            return 'Dragon Tiger'
        if ref.startswith('TP-') or 'TEEN' in desc:
            return 'Teen Patti'
        if ref.startswith('L7') or ref.startswith('LUCKY') or 'LUCKY' in desc:
            return 'Lucky 7'
        if ref.startswith('RUMMY') or 'RUMMY' in desc:
            return 'Rummy'
        return 'Casino Game'

    @staticmethod
    def _parse_rate(description: str, default_rate: Decimal) -> float:
        import re
        if 'game loss revenue' in (description or '').lower():
            return 100.0
        match = re.search(r'(?:Agent|Admin)\s+([\d.]+)%\s+win\s+commission', description or '', re.IGNORECASE)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                pass
        return float(default_rate)

    @classmethod
    def get_agent_commission_report(
        cls,
        agent_user,
        date_range: str = 'all',
        game: str = 'all',
        search: str = '',
        sort_by: str = 'date',
        sort_order: str = 'desc',
        page: int = 1,
        page_size: int = 10,
    ) -> dict:
        """
        Aggregate real agent commission earnings from downline player wins:
        - Time-window summary (total, today, this_week, this_month)
        - Per-user breakdown (by_user)
        - Per-game breakdown (by_game)
        - Filtered, sorted, paginated ledger rows (results)
        """
        from datetime import timedelta
        from django.utils import timezone

        agent_profile = AgentProfile.objects.filter(user=agent_user).first()
        default_rate = agent_profile.commission_percentage if agent_profile else Decimal('0.00')

        from django.db.models import Q

        is_admin = getattr(agent_user, 'role', '') == 'ADMIN' or getattr(agent_user, 'is_superuser', False)
        owner_filter = (Q(user__role='ADMIN') | Q(user__is_superuser=True)) if is_admin else Q(user=agent_user)

        desc_filter = (
            (Q(description__icontains='win commission') | Q(description__icontains='game loss revenue'))
            if is_admin
            else Q(description__icontains='win commission')
        )

        qs = (
            WalletTransaction.objects
            .select_related('performed_by')
            .filter(
                owner_filter,
                desc_filter,
                transaction_type=WalletTransaction.TransactionType.CREDIT,
            )
            .order_by('-created_at')
        )

        now = timezone.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = today_start - timedelta(days=today_start.weekday())
        month_start = today_start.replace(day=1)

        total = Decimal('0.00')
        today = Decimal('0.00')
        this_week = Decimal('0.00')
        this_month = Decimal('0.00')

        by_user_map = {}
        by_game_map = {}
        all_rows = []
        games_set = set()

        for tx in qs:
            amt = tx.amount or Decimal('0.00')
            total += amt
            if tx.created_at >= today_start:
                today += amt
            if tx.created_at >= week_start:
                this_week += amt
            if tx.created_at >= month_start:
                this_month += amt

            player = tx.performed_by
            p_id = str(player.id) if player else 'unknown'
            p_username = player.username if player else 'Player'
            p_name = (
                f"{player.first_name} {player.last_name}".strip() or p_username
                if player
                else 'Player'
            )
            game_name = cls._resolve_game_name(tx.reference_id, tx.description)
            games_set.add(game_name)
            rate = cls._parse_rate(tx.description, default_rate)

            # Per-user aggregation
            if p_id not in by_user_map:
                by_user_map[p_id] = {
                    'user_id': p_id,
                    'username': p_username,
                    'name': p_name,
                    'total_commission': Decimal('0.00'),
                    'wins_count': 0,
                    'last_earned_at': tx.created_at.isoformat(),
                }
            by_user_map[p_id]['total_commission'] += amt
            by_user_map[p_id]['wins_count'] += 1

            # Per-game aggregation
            if game_name not in by_game_map:
                by_game_map[game_name] = {
                    'game': game_name,
                    'total_commission': Decimal('0.00'),
                    'wins_count': 0,
                    'last_earned_at': tx.created_at.isoformat(),
                }
            by_game_map[game_name]['total_commission'] += amt
            by_game_map[game_name]['wins_count'] += 1

            all_rows.append({
                'id': str(tx.id),
                'date': tx.created_at.isoformat(),
                'created_at_dt': tx.created_at,
                'user_id': p_id,
                'user_name': p_name,
                'username': p_username,
                'game': game_name,
                'reference_id': tx.reference_id or '',
                'commission_rate': rate,
                'commission_earned': float(amt),
                'description': tx.description,
            })

        # Filter rows
        filtered = all_rows
        if date_range == 'today':
            filtered = [r for r in filtered if r['created_at_dt'] >= today_start]
        elif date_range == 'week':
            filtered = [r for r in filtered if r['created_at_dt'] >= week_start]
        elif date_range == 'month':
            filtered = [r for r in filtered if r['created_at_dt'] >= month_start]

        if game and game.lower() != 'all':
            filtered = [r for r in filtered if r['game'].lower() == game.lower()]

        if search:
            q = search.strip().lower()
            filtered = [
                r for r in filtered
                if q in r['user_name'].lower()
                or q in r['username'].lower()
                or q in r['game'].lower()
                or q in r['reference_id'].lower()
            ]

        reverse = (sort_order or 'desc').lower() != 'asc'
        if sort_by in ('commissionEarned', 'commission_earned'):
            filtered.sort(key=lambda r: r['commission_earned'], reverse=reverse)
        else:
            filtered.sort(key=lambda r: r['created_at_dt'], reverse=reverse)

        total_count = len(filtered)
        page_size = max(1, min(int(page_size or 10), 100))
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        page = max(1, min(int(page or 1), total_pages))
        start = (page - 1) * page_size
        page_rows = [
            {k: v for k, v in row.items() if k != 'created_at_dt'}
            for row in filtered[start:start + page_size]
        ]

        by_user = sorted(
            [
                {**u, 'total_commission': float(u['total_commission'])}
                for u in by_user_map.values()
            ],
            key=lambda x: x['total_commission'],
            reverse=True,
        )
        by_game = sorted(
            [
                {**g, 'total_commission': float(g['total_commission'])}
                for g in by_game_map.values()
            ],
            key=lambda x: x['total_commission'],
            reverse=True,
        )

        return {
            'summary': {
                'total': float(total),
                'today': float(today),
                'this_week': float(this_week),
                'this_month': float(this_month),
                'commission_rate': float(default_rate),
            },
            'by_user': by_user,
            'by_game': by_game,
            'available_games': sorted(games_set),
            'results': page_rows,
            'total_count': total_count,
            'page': page,
            'page_size': page_size,
            'total_pages': total_pages,
        }

