from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("publishing", "0007_assistant_request_log"),
    ]

    operations = [
        migrations.AddField(
            model_name="postplan",
            name="quality_check",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text="Kết quả tự chấm checklist tiêu chí chất lượng (GĐ1).",
            ),
        ),
        migrations.AlterField(
            model_name="postplan",
            name="draft_type",
            field=models.CharField(
                blank=True,
                choices=[
                    ("", "Bài thường"),
                    ("reel", "Reel 20-30s + caption"),
                    ("caption", "Caption"),
                    ("one_lesson_a_day", "One Lesson a Day"),
                    ("video_script", "Kịch bản video ngắn"),
                    ("weekly_plan", "Kế hoạch nội dung tuần"),
                ],
                default="",
                help_text="Loại bản nháp do agent truyền thông soạn (GĐ1).",
                max_length=30,
            ),
        ),
    ]
