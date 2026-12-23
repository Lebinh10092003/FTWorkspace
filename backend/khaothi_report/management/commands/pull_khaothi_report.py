from django.core.management.base import BaseCommand, CommandError

from khaothi_report.feed import FeedBusy, FeedError, pull


class Command(BaseCommand):
    help = 'Lấy số liệu báo cáo từ khaothi.fermat.vn (chỉ đọc, chỉ tải mùa thi có thay đổi).'

    def handle(self, *args, **options):
        try:
            result = pull()
        except FeedBusy as busy:
            self.stdout.write(str(busy))
            return
        except FeedError as error:
            raise CommandError(str(error)) from None
        if result is None:
            self.stdout.write('Chưa kết nối với khảo thí, không có gì để lấy.')
            return
        self.stdout.write('Đổi {changed}, bỏ {removed}, tổng {total} mùa thi.'.format(**result))
