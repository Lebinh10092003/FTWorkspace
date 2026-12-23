"""Số liệu báo cáo lấy từ khaothi.fermat.vn (chốt 23/12/2026): khảo thí là nguồn chính, workspace chỉ đọc.

Bảng riêng, không trộn với `examination` (hồ sơ thí sinh, Google Sheet). Mỗi mùa thi là một dòng, thay trọn mỗi khi bên
khảo thí có thay đổi, nên thứ bị xóa ở bên đó cũng mất ở đây."""

from django.db import models


class KhaothiSeason(models.Model):
    season_id = models.PositiveBigIntegerField(primary_key=True)  # mã mùa thi bên khảo thí
    digest = models.CharField(max_length=64)
    # Gói số liệu nguyên trạng (backend/apps/reporting/feed.py của khảo thí). Chỉ có mã thí sinh, không có họ tên.
    pack = models.JSONField()
    summary = models.JSONField(default=dict)
    changed_at = models.DateTimeField()


class KhaothiFeed(models.Model):
    """Kết nối tới cổng số liệu: đúng một dòng (pk=1)."""

    key_encrypted = models.TextField(blank=True, default='')
    key_hint = models.CharField(max_length=20, blank=True, default='')
    catalog = models.JSONField(default=dict)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True, default='')

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]
