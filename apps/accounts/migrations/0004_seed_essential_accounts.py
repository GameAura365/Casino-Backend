from django.db import migrations


def seed_accounts_forward(apps, schema_editor):
    # Seeding is handled by AccountsConfig.post_migrate once every table the
    # seeder needs (wallets, agents, accounts) exists. Running it inside a
    # migration logs "no such table: wallets_wallet" on a fresh database and
    # can silently skip the demo accounts. Kept as a no-op for migration state.
    return


def seed_accounts_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_passwordresetrequest'),
    ]

    operations = [
        migrations.RunPython(seed_accounts_forward, seed_accounts_reverse),
    ]

