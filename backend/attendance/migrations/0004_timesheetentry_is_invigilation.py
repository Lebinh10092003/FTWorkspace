from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("attendance", "0003_timesheeteditlog"),
    ]

    operations = [
        migrations.AddField(
            model_name="timesheetentry",
            name="is_invigilation",
            field=models.BooleanField(default=False),
        ),
    ]
