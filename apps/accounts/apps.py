from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.accounts'
    verbose_name = 'Accounts & Authentication'

    def ready(self):
        import sys
        import apps.accounts.signals  # noqa
        from django.db.models.signals import post_migrate

        seeded = False

        def on_post_migrate(sender, **kwargs):
            # post_migrate fires once per app. Wait until the tables used by
            # the seeder (wallets/agents/accounts) all exist, otherwise a fresh
            # database logs "no such table" and never seeds the demo accounts.
            nonlocal seeded
            if seeded or 'test' in sys.argv:
                return
            try:
                from django.db import connection
                with connection.cursor() as cursor:
                    tables = set(connection.introspection.table_names(cursor))
                required = {'accounts_user', 'accounts_userprofile', 'wallets_wallet', 'agents_agentprofile'}
                if not required.issubset(tables):
                    return
                from apps.accounts.seeder import seed_essential_accounts
                seed_essential_accounts(verbosity=0)
                seeded = True
            except Exception:
                pass

        post_migrate.connect(on_post_migrate)

        # On server run, ensure essential accounts exist
        if any(cmd in sys.argv for cmd in ['runserver', 'daphne']):
            try:
                from django.db import connection
                with connection.cursor() as cursor:
                    tables = connection.introspection.table_names(cursor)
                    if 'accounts_user' in tables:
                        from apps.accounts.seeder import seed_essential_accounts
                        seed_essential_accounts(verbosity=0)
            except Exception:
                pass
