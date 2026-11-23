from django.core.management.base import BaseCommand
from apps.accounts.seeder import seed_essential_accounts


class Command(BaseCommand):
    help = "Seeds all essential platform accounts (Admin, Agent, User) into the active database."

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("Seeding essential platform accounts..."))
        seed_essential_accounts(verbosity=1)
        self.stdout.write(self.style.SUCCESS("All platform accounts seeded successfully!"))

