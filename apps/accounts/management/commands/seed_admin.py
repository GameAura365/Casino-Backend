from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

User = get_user_model()


class Command(BaseCommand):
    help = "Seeds or updates default platform superadmin account."

    def add_arguments(self, parser):
        parser.add_argument('--username', type=str, default='admin')
        parser.add_argument('--password', type=str, default='Admin@123')
        parser.add_argument('--email', type=str, default='admin@aura365.exchange')
        parser.add_argument('--phone', type=str, default='+919800000001')
        parser.add_argument('--name', type=str, default='Aura Administrator')

    def handle(self, *args, **options):
        username = options['username'].strip().lower()
        password = options['password']
        email = options['email'].strip().lower()
        phone = options['phone'].strip()
        name = options['name'].strip()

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

        self.stdout.write(self.style.NOTICE(f"Credentials -> Username: {username} | Email: {email} | Password: {password}"))

