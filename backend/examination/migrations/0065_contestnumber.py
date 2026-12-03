import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """SBD theo năm học cho các cuộc thi FermatTech (chốt 03/12/2026)."""

    dependencies = [('examination', '0064_school_registration_sequence')]

    operations = [
        migrations.CreateModel(
            name='ContestNumber',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('academic_year', models.CharField(max_length=20)),
                ('sbd', models.CharField(max_length=20)),
                ('sequence', models.PositiveIntegerField()),
                ('birth_yy', models.CharField(max_length=2)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('candidate', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='contest_numbers', to='examination.candidate')),
            ],
            options={'constraints': [
                models.UniqueConstraint(fields=('academic_year', 'candidate'), name='unique_contest_number_candidate'),
                models.UniqueConstraint(fields=('academic_year', 'sequence'), name='unique_contest_number_sequence'),
            ]},
        ),
    ]
