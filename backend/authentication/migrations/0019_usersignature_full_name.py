from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('authentication', '0018_user_signature'),
    ]

    operations = [
        migrations.AddField(
            model_name='usersignature',
            name='full_name',
            field=models.CharField(blank=True, default='', max_length=120),
        ),
    ]
