from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.accounts'
    verbose_name = 'Accounts & Authentication'

    def ready(self):
        import sys
        import apps.accounts.signals  # noqa
        from django.db.models.signals import post_migrate

        def on_post_migrate(sender, **kwargs):
            if sender.name == self.name:
                try:
                    from apps.accounts.seeder import seed_essential_accounts
                    seed_essential_accounts(verbosity=0)
                except Exception:
                    pass

        post_migrate.connect(on_post_migrate, sender=self)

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
