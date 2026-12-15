from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('documents', '0013_funding_approver'),
    ]

    operations = [
        migrations.CreateModel(
            name='FundingEvidence',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('draft_id', models.UUIDField(db_index=True)),
                ('uploader_email', models.EmailField(max_length=254)),
                ('name', models.CharField(max_length=255)),
                ('kind', models.CharField(default='pdf', max_length=12)),
                ('mime', models.CharField(blank=True, default='', max_length=100)),
                ('size', models.PositiveBigIntegerField(default=0)),
                ('page_count', models.PositiveIntegerField(default=1)),
                ('raw_path', models.CharField(max_length=255)),
                ('source_path', models.CharField(max_length=255)),
                ('selection', models.JSONField(blank=True, default=list)),
                ('position', models.PositiveIntegerField(default=0)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'ordering': ['position', 'id']},
        ),
    ]
