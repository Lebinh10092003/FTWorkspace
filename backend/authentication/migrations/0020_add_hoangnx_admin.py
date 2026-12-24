"""Thêm anh Nguyễn Xuân Hoàng làm Quản trị viên, phòng Ban lãnh đạo (chốt 24/12/2026).

Tài khoản đăng nhập được tạo với mật khẩu không dùng được: chưa ai đăng nhập
được cho tới khi quản trị viên bấm "Đặt lại mật khẩu" trong Quản lý nhân viên.
Nếu hồ sơ đã có thì chỉ nâng quyền và thêm phòng ban, giữ nguyên các trường khác.
"""

from django.contrib.auth.hashers import make_password
from django.db import migrations

EMAIL = "hoangnx@fermat.edu.vn"
NAME = "Nguyễn Xuân Hoàng"
DEPARTMENT = ("Ban lãnh đạo", "LEADERSHIP")
DEFAULT_MODULES = ["attendance", "email-builder", "qr-generator", "signature-builder", "work-schedule"]


def add_admin(apps, schema_editor):
    Department = apps.get_model("authentication", "Department")
    UserProfile = apps.get_model("authentication", "UserProfile")
    User = apps.get_model("auth", "User")

    department, _ = Department.objects.get_or_create(
        name=DEPARTMENT[0], defaults={"code": DEPARTMENT[1], "is_active": True},
    )
    profile, created = UserProfile.objects.get_or_create(
        email=EMAIL,
        defaults={
            "name": NAME,
            "role": "ADMIN",
            "department": department,
            "employment_status": "ACTIVE",
            "access_modules": DEFAULT_MODULES,
        },
    )
    if not created:
        profile.role = "ADMIN"
        profile.name = profile.name or NAME
        profile.department = profile.department or department
        if profile.employment_status != "ACTIVE":
            profile.employment_status = "ACTIVE"
        profile.save()
    profile.departments.add(department)

    if not User.objects.filter(username__iexact=EMAIL).exists():
        User.objects.create(
            username=EMAIL, email=EMAIL, password=make_password(None), is_active=True,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("authentication", "0019_usersignature_full_name"),
    ]

    operations = [
        migrations.RunPython(add_admin, migrations.RunPython.noop),
    ]
