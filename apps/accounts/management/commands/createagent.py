"""
Management command to provision or seed an Agent account.
Usage:
    python manage.py createagent
    python manage.py createagent --username operator1 --email op1@example.com --password "PermanentPass@2026" --name "Master Agent" --phone "+919876501234"
"""
import getpass
import random
from decimal import Decimal
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model
from apps.agents.models import AgentProfile
from apps.wallets.services import WalletService

User = get_user_model()


class Command(BaseCommand):
    help = "Creates or updates an Agent account for managing downline users and credentials."

    def add_arguments(self, parser):
        parser.add_argument('--username', type=str, help="Unique username for the agent.")
        parser.add_argument('--email', type=str, help="Unique email address for the agent.")
        parser.add_argument('--password', type=str, help="Password for the agent.")
        parser.add_argument('--name', type=str, help="Display name of the agent.")
        parser.add_argument('--phone', type=str, help="Contact phone number (e.g. +919876501234).")
        parser.add_argument('--commission', type=float, default=10.0, help="Commission percentage (default: 10.0).")
        parser.add_argument('--code', type=str, help="Unique agent referral code (optional).")
        parser.add_argument('--no-input', '--noinput', action='store_true', help="Disable interactive prompts.")

    def handle(self, *args, **options):
        no_input = options.get('no_input', False)

        username = options.get('username')
        email = options.get('email')
        password = options.get('password')
        name = options.get('name')
        phone = options.get('phone')
        commission = options.get('commission') or 10.0
        code = options.get('code')

        # Interactive prompts if arguments omitted and not running --no-input
        if not no_input:
            if not username:
                username = input("Agent username: ").strip().lower()
            if not email:
                email = input("Agent email address: ").strip().lower()
            if not name:
                name = input("Agent full name: ").strip()
            if not phone:
                phone = input("Agent phone number (optional, press Enter to auto-generate): ").strip()
            if not password:
                while True:
                    pwd1 = getpass.getpass("Agent password: ")
                    pwd2 = getpass.getpass("Confirm password: ")
                    if pwd1 == pwd2 and pwd1:
                        password = pwd1
                        break
                    self.stdout.write(self.style.ERROR("Passwords do not match or empty. Try again."))

        if not username:
            raise CommandError("Username is required.")
        if not email:
            raise CommandError("Email is required.")
        if not password:
            raise CommandError("Password is required.")

        username = username.strip().lower()
        email = email.strip().lower()
        name = (name or username.capitalize()).strip()

        if not phone or not phone.strip():
            candidate_phone = f"+9198{random.randint(10000000, 99999999)}"
            while User.objects.filter(phone=candidate_phone).exists():
                candidate_phone = f"+9198{random.randint(10000000, 99999999)}"
            phone = candidate_phone
        else:
            phone = phone.strip()

        agent_user = User.objects.filter(username__iexact=username).first()
        if not agent_user:
            agent_user = User.objects.filter(email__iexact=email).first()

        created = False
        if agent_user:
            agent_user.username = username
            agent_user.email = email
            agent_user.name = name
            agent_user.phone = phone
            agent_user.role = User.Role.AGENT
            agent_user.is_active = True
            agent_user.is_verified = True
            agent_user.must_change_password = False
            agent_user.is_first_login = False
            agent_user.set_password(password)
            agent_user.save()
            action_msg = f"Updated existing agent '{username}'"
        else:
            agent_user = User.objects.create_user(
                username=username,
                email=email,
                phone=phone,
                name=name,
                password=password,
                role=User.Role.AGENT,
                is_active=True,
                is_verified=True
            )
            agent_user.must_change_password = False
            agent_user.is_first_login = False
            agent_user.save(update_fields=['must_change_password', 'is_first_login'])
            created = True
            action_msg = f"Created new agent '{username}'"

        # Setup AgentProfile
        agent_profile, _ = AgentProfile.objects.get_or_create(user=agent_user)
        agent_profile.can_manage_user_status = True
        agent_profile.status = AgentProfile.Status.ACTIVE
        agent_profile.is_active = True
        agent_profile.commission_percentage = Decimal(str(commission))
        if code:
            agent_profile.agent_code = code.strip().upper()
        elif not agent_profile.agent_code:
            agent_profile.agent_code = f"AGT{agent_user.id:04d}"
        agent_profile.save()

        # Provision wallet
        WalletService.get_or_create_wallet(agent_user)

        self.stdout.write(self.style.SUCCESS(f"\n[OK] {action_msg} successfully!"))
        self.stdout.write(self.style.NOTICE(f"--------------------------------------------------"))
        self.stdout.write(self.style.NOTICE(f"  Agent ID     : {agent_user.id}"))
        self.stdout.write(self.style.NOTICE(f"  Username     : {username}"))
        self.stdout.write(self.style.NOTICE(f"  Email        : {email}"))
        self.stdout.write(self.style.NOTICE(f"  Phone        : {phone}"))
        self.stdout.write(self.style.NOTICE(f"  Agent Code   : {agent_profile.agent_code}"))
        self.stdout.write(self.style.NOTICE(f"  Role         : {agent_user.role}"))
        self.stdout.write(self.style.NOTICE(f"  Commission   : {agent_profile.commission_percentage}%"))
        self.stdout.write(self.style.NOTICE(f"--------------------------------------------------\n"))
