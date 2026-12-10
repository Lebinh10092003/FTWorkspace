from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('documents', '0012_funding_edit_log'),
    ]

    operations = [
        migrations.AddField(
            model_name='fundingproposalrecord',
            name='approver_email',
            field=models.EmailField(blank=True, default='', max_length=254),
        ),
    ]
