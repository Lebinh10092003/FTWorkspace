from django.db import migrations, models


class Migration(migrations.Migration):
    """Một trường có thể có nhiều yêu cầu đối soát trong một kỳ (chốt 01/12/2026)."""

    dependencies = [('examination', '0063_round_day_without_occurrence')]

    operations = [
        migrations.RemoveConstraint(model_name='schoolregistration', name='unique_school_registration_session'),
        migrations.AddField(model_name='schoolregistration', name='sequence', field=models.PositiveSmallIntegerField(default=1)),
        migrations.AddConstraint(
            model_name='schoolregistration',
            constraint=models.UniqueConstraint(fields=['partner_id', 'session', 'sequence'], name='unique_school_registration_request'),
        ),
    ]
