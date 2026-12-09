from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('documents', '0011_funding_signing'),
    ]

    operations = [
        migrations.AddField(
            model_name='fundingproposalrecord',
            name='edit_log',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
