from django.db import migrations


def seed_accounts_forward(apps, schema_editor):
    try:
        from apps.accounts.seeder import seed_essential_accounts
        seed_essential_accounts(verbosity=0)
    except Exception:
        pass


def seed_accounts_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_passwordresetrequest'),
    ]

    operations = [
        migrations.RunPython(seed_accounts_forward, seed_accounts_reverse),
    ]

