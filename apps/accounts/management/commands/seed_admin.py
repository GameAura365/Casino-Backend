"""
Management command to seed or update the platform superadmin account.

Passwords are never printed. Supply one via SEED_ADMIN_PASSWORD or --password;
otherwise a random password is generated locally and intentionally not displayed.
"""
import os
import secrets

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

User = get_user_model()


class Command(BaseCommand):
    help = "Seeds or updates default platform superadmin account."

    def add_arguments(self, parser):
        parser.add_argument('--username', type=str, default='admin')
        parser.add_argument(
            '--password',
            type=str,
            default=None,
            help='Optional admin password (prefer the SEED_ADMIN_PASSWORD environment variable).',
        )
        parser.add_argument('--email', type=str, default='admin@aura365.exchange')
        parser.add_argument('--phone', type=str, default='+919800000001')
        parser.add_argument('--name', type=str, default='Aura Administrator')

    def handle(self, *args, **options):
        username = options['username'].strip().lower()
        email = options['email'].strip().lower()
        phone = options['phone'].strip()
        name = options['name'].strip()

        password = (options.get('password') or os.getenv('SEED_ADMIN_PASSWORD') or '').strip()
        generated_password = not password
        if generated_password:
            password = f"{secrets.token_urlsafe(18)}Aa1!"

        admin_user = User.objects.filter(username__iexact=username).first()
        if not admin_user:
            admin_user = User.objects.filter(email__iexact=email).first()

        if admin_user:
            admin_user.username = username
            admin_user.email = email
            admin_user.phone = phone
            admin_user.name = name
            admin_user.role = User.Role.ADMIN
            admin_user.is_staff = True
            admin_user.is_superuser = True
            admin_user.is_active = True
            admin_user.is_verified = True
            admin_user.must_change_password = False
            admin_user.is_first_login = False
            # Do not overwrite an existing password with a random one.
            if not generated_password:
                admin_user.set_password(password)
            admin_user.save()
            self.stdout.write(self.style.SUCCESS(f"Successfully updated admin account '{username}'."))
        else:
            admin_user = User.objects.create_superuser(
                username=username,
                email=email,
                phone=phone,
                name=name,
                password=password,
                role=User.Role.ADMIN,
                is_staff=True,
                is_superuser=True,
                is_active=True,
                is_verified=True
            )
            admin_user.must_change_password = False
            admin_user.is_first_login = False
            admin_user.save(update_fields=['must_change_password', 'is_first_login'])
            self.stdout.write(self.style.SUCCESS(f"Successfully created default admin account '{username}'."))

        if generated_password:
            self.stdout.write(self.style.NOTICE(
                "No admin password was configured; a random password was generated locally "
                "and is not displayed. Set SEED_ADMIN_PASSWORD or pass --password to choose one."
            ))
        else:
            self.stdout.write(self.style.NOTICE(f"Admin account ready: {username} | Email: {email}"))
