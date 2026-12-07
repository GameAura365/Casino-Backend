"""
apps/accounts/seeder.py
Ensures essential platform accounts (Admin, Agent, User) are seeded with verified
credentials and wallets in the local SQLite database.
"""
from decimal import Decimal
import logging
import os
import secrets

from django.db import transaction
from django.contrib.auth import get_user_model

logger = logging.getLogger(__name__)


def _configured_seed_password(env_name):
    """Return an operator-provided seed password, or None when not configured."""
    return (os.getenv(env_name) or '').strip() or None


def _generated_seed_password():
    """Generate a strong random password locally; it is never logged or printed."""
    return f"{secrets.token_urlsafe(18)}Aa1!"


def seed_essential_accounts(verbosity=1):
    """
    Seeds or updates default SuperAdmin, Agents, and Player/User accounts.
    Idempotent and safe to run on startup or post_migrate.
    """
    User = get_user_model()
    from apps.wallets.models import Wallet
    from apps.wallets.services import WalletService
    from apps.agents.models import AgentProfile
    from apps.accounts.models import UserProfile

    # 1. Super Admin Account
    admin_data = {
        'username': 'admin',
        'email': 'admin@aura365.exchange',
        'phone': '+919800000001',
        'name': 'Aura Administrator',
        'role': User.Role.ADMIN,
    }
    admin_password = _configured_seed_password('SEED_ADMIN_PASSWORD')

    try:
        with transaction.atomic():
            admin_user = (
                User.objects.filter(username__iexact=admin_data['username']).first()
                or User.objects.filter(email__iexact=admin_data['email']).first()
            )
            if not admin_user:
                admin_user = User.objects.create_superuser(
                    username=admin_data['username'],
                    email=admin_data['email'],
                    phone=admin_data['phone'],
                    name=admin_data['name'],
                    password=admin_password or _generated_seed_password(),
                    role=User.Role.ADMIN,
                    is_staff=True,
                    is_superuser=True,
                    is_active=True,
                    is_verified=True
                )
            else:
                admin_user.role = User.Role.ADMIN
                admin_user.is_staff = True
                admin_user.is_superuser = True
                admin_user.is_active = True
                admin_user.is_verified = True
                admin_user.must_change_password = False
                admin_user.is_first_login = False
                # Preserve an existing password unless one was explicitly configured.
                if admin_password:
                    admin_user.set_password(admin_password)
                admin_user.save()

            Wallet.objects.get_or_create(user=admin_user)
            if verbosity > 0:
                print(f"[OK] Admin account ready: {admin_user.username}")
    except Exception as exc:
        logger.warning(f"Failed to seed admin: {exc}")

    # 2. Agent Accounts
    agents_data = [
        {
            'username': 'agent',
            'email': 'agent@gmail.com',
            'phone': '4578502987',
            'name': 'Agent Burrapadu',
            'coins': Decimal('50000.00'),
            'code': 'AG4578BURRA'
        },
        {
            'username': 'operator1',
            'email': 'operator1@aura365.exchange',
            'phone': '9876501234',
            'name': 'Master Operator Agent',
            'coins': Decimal('50000.00'),
            'code': 'AGOP1001'
        }
    ]

    for ag in agents_data:
        try:
            agent_password = _configured_seed_password('SEED_AGENT_PASSWORD')
            with transaction.atomic():
                agent_user = (
                    User.objects.filter(username__iexact=ag['username']).first()
                    or User.objects.filter(phone=ag['phone']).first()
                    or User.objects.filter(email__iexact=ag['email']).first()
                )
                if not agent_user:
                    agent_user = User.objects.create_user(
                        username=ag['username'],
                        email=ag['email'],
                        phone=ag['phone'],
                        name=ag['name'],
                        password=agent_password or _generated_seed_password(),
                        role=User.Role.AGENT,
                        is_active=True,
                        is_verified=True
                    )
                else:
                    agent_user.username = ag['username']
                    agent_user.phone = ag['phone']
                    agent_user.email = ag['email']
                    agent_user.name = ag['name']
                    agent_user.role = User.Role.AGENT
                    agent_user.is_active = True
                    agent_user.is_verified = True
                    agent_user.must_change_password = False
                    agent_user.is_first_login = False
                    if agent_password:
                        agent_user.set_password(agent_password)
                    agent_user.save()

                AgentProfile.objects.get_or_create(
                    user=agent_user,
                    defaults={'agent_code': ag['code'], 'commission_percentage': Decimal('10.00')}
                )
                w, _ = Wallet.objects.get_or_create(user=agent_user)
                if w.available_coins < ag['coins']:
                    diff = ag['coins'] - w.available_coins
                    try:
                        WalletService.credit_coins(
                            agent_user,
                            diff,
                            tx_type='CREDIT',
                            description="Initial agent platform balance provisioning"
                        )
                    except Exception:
                        w.available_coins = ag['coins']
                        w.save(update_fields=['available_coins'])

                if verbosity > 0:
                    print(f"[OK] Agent account ready: {agent_user.username} | Phone: {agent_user.phone}")
        except Exception as exc:
            logger.warning(f"Failed to seed agent {ag['username']}: {exc}")

    # 3. Player / User Accounts
    users_data = [
        {
            'username': 'player_one_99',
            'email': 'player_one_99@aura365.exchange',
            'phone': '9876599888',
            'name': 'Player One',
            'coins': Decimal('1500.00'),
            'agent_username': 'agent'
        },
        {
            'username': 'rohitsharma',
            'email': 'rohit.sharma@aura365.exchange',
            'phone': '9812345678',
            'name': 'Rohit Sharma',
            'coins': Decimal('5000.00'),
            'agent_username': 'operator1'
        },
        {
            'username': 'burrapadu',
            'email': 'burrapadu@gmail.com',
            'phone': '9898675654',
            'name': 'Burrapadu Player',
            'coins': Decimal('5000.00'),
            'agent_username': 'agent'
        },
        {
            'username': 'srihasuu',
            'email': 'srihasuu@gmail.com',
            'phone': '8519957968',
            'name': 'Srihasuu Player',
            'coins': Decimal('5000.00'),
            'agent_username': 'operator1'
        },
        {
            'username': 'first_user',
            'email': 'first_user@aura365.exchange',
            'phone': '9876543210',
            'name': 'Player One Mock',
            'coins': Decimal('50000.00'),
            'agent_username': None
        }
    ]

    for usr in users_data:
        try:
            user_password = _configured_seed_password('SEED_USER_PASSWORD')
            with transaction.atomic():
                player = (
                    User.objects.filter(username__iexact=usr['username']).first()
                    or User.objects.filter(phone=usr['phone']).first()
                    or User.objects.filter(email__iexact=usr['email']).first()
                )
                if not player:
                    player = User.objects.create_user(
                        username=usr['username'],
                        email=usr['email'],
                        phone=usr['phone'],
                        name=usr['name'],
                        password=user_password or _generated_seed_password(),
                        role=User.Role.USER,
                        is_active=True,
                        is_verified=True
                    )
                else:
                    player.username = usr['username']
                    player.phone = usr['phone']
                    player.email = usr['email']
                    player.name = usr['name']
                    player.role = User.Role.USER
                    player.is_active = True
                    player.is_verified = True
                    player.must_change_password = False
                    player.is_first_login = False
                    if user_password:
                        player.set_password(user_password)
                    player.save()

                profile, _ = UserProfile.objects.get_or_create(user=player)
                if usr.get('agent_username'):
                    ag_user = User.objects.filter(role=User.Role.AGENT, username=usr['agent_username']).first()
                    if ag_user:
                        profile.agent = ag_user
                        profile.save(update_fields=['agent'])
                w, _ = Wallet.objects.get_or_create(user=player)
                if w.available_coins < usr['coins']:
                    diff = usr['coins'] - w.available_coins
                    try:
                        WalletService.credit_coins(
                            player,
                            diff,
                            tx_type='CREDIT',
                            description="Initial player welcome balance provisioning"
                        )
                    except Exception:
                        w.available_coins = usr['coins']
                        w.save(update_fields=['available_coins'])

                if verbosity > 0:
                    print(f"[OK] Player account ready: {player.username} | Phone: {player.phone}")
        except Exception as exc:
            logger.warning(f"Failed to seed user {usr['username']}: {exc}")
