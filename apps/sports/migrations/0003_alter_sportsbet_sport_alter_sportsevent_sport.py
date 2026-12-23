from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sports', '0002_sportsbet'),
    ]

    operations = [
        migrations.AlterField(
            model_name='sportsbet',
            name='sport',
            field=models.CharField(
                choices=[
                    ('cricket', 'Cricket'),
                    ('football', 'Football'),
                    ('tennis', 'Tennis'),
                    ('horse-racing', 'Horse Racing'),
                    ('greyhound', 'Greyhound'),
                ],
                db_index=True,
                max_length=24,
            ),
        ),
        migrations.AlterField(
            model_name='sportsevent',
            name='sport',
            field=models.CharField(
                choices=[
                    ('cricket', 'Cricket'),
                    ('football', 'Football'),
                    ('tennis', 'Tennis'),
                    ('horse-racing', 'Horse Racing'),
                    ('greyhound', 'Greyhound'),
                ],
                db_index=True,
                max_length=24,
            ),
        ),
    ]

