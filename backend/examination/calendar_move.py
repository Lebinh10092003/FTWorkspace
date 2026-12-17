"""Đổi ngày thi trên Lịch thi kéo theo dữ liệu của kỳ (chốt 17/12/2026).

Kéo thả hoặc "Đổi ngày" một vòng/đợt trên Lịch thi lưu ngày mới vào cấu hình kỳ
(``views.session_calendar_date``) và kéo theo:
- ngày thi của các thí sinh đã xếp vào vòng/đợt đó (ca, giờ, phòng giữ nguyên);
- file phân phòng gắn với ngày của đợt (``sheet_tab`` của nguồn ``room-output``);
- tab khảo thí của kỳ: tiêu đề khối "VÒNG n · ĐỢT k (dd/mm/yyyy)" và ô "Ngày thi"
  của khối đó ghi ngày mới. Không đổi tiêu đề thì web bỏ qua khối có ngày lệch
  lịch đợt, nên đợt vừa dời sẽ ngừng đồng bộ.

Phần Sheet chạy sau khi lưu, trong một luồng nền, giữ khóa của bộ ghi Sheet như
hàng đợi; trước khi ghi, thay đổi người dùng gõ trên tab được nhập vào web
(như ``drain_session_sheet_queue``). Hàng ghi của thí sinh chỉ vào hàng đợi sau
khi tiêu đề đã đổi, để bộ quét không đọc ngày cũ của khối mới đổi tên đè lên web.
Lỗi Sheet không hoàn tác việc đổi ngày trên web; nhật ký kỳ ghi lại để xử lý.
"""
import logging
import re
import threading
from datetime import date

from django.db import close_old_connections, connection
from django.db.models import Q
from django.utils import timezone

from .models import ExaminationSheet, RoundResult

logger = logging.getLogger(__name__)

VN_DATE = re.compile(r'^\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$')


def day_of(value):
    """YYYY-MM-DD of an ISO or dd/mm/yyyy text, else ''."""
    text = str(value or '').strip()
    iso = re.match(r'^(\d{4})-(\d{2})-(\d{2})', text)
    try:
        if iso:
            return date(int(iso[1]), int(iso[2]), int(iso[3])).isoformat()
        vn = VN_DATE.match(text)
        if vn:
            return date(int(vn[3]), int(vn[2]), int(vn[1])).isoformat()
    except ValueError:
        return ''
    return ''


def same_format(original, new_day):
    """The new day written the way the old value was (dd/mm/yyyy or ISO)."""
    if VN_DATE.match(str(original or '')):
        return date.fromisoformat(new_day).strftime('%d/%m/%Y')
    return new_day


def move_round_results(session, round_data, old_day, new_day, moved_slot_ids):
    """Give the moved vòng/đợt's candidates the new exam date; return their candidate ids.

    A result belongs to the move when its exam date is the old day and it is not
    pinned to another batch (an ``occurrence_id`` of a slot that did not move).
    Saved without signals: the Sheet rows are queued after the tab is relabelled.
    """
    round_id = str(round_data.get('id') or '')
    round_name = str(round_data.get('name') or '').strip()
    slot_ids = {str(slot.get('id') or '') for slot in round_data.get('slots') or [] if isinstance(slot, dict) and slot.get('id')}
    scope = Q(round_id=round_id)
    if round_name:
        scope |= Q(round_id='', round_name__iexact=round_name)
    changed, candidate_ids = [], set()
    now = timezone.now()
    for result in RoundResult.objects.filter(participation__session=session).filter(scope).select_related('participation'):
        if day_of(result.exam_date) != old_day:
            continue
        if result.occurrence_id and result.occurrence_id in slot_ids and result.occurrence_id not in moved_slot_ids:
            continue
        result.exam_date = same_format(result.exam_date, new_day)
        result.updated_at = now
        changed.append(result)
        candidate_ids.add(result.participation.candidate_id)
    RoundResult.objects.bulk_update(changed, ['exam_date', 'updated_at'])
    return sorted(candidate_ids)


def move_room_sheets(session, old_day, new_day):
    """The room file attached to the moved đợt follows its date."""
    moved = 0
    for sheet in ExaminationSheet.objects.filter(session_id=session.pk, stage='room-output'):
        if day_of(sheet.sheet_tab) != old_day:
            continue
        old_text = sheet.sheet_tab
        sheet.sheet_tab = same_format(old_text, new_day)
        sheet.name = str(sheet.name or '').replace(old_text, sheet.sheet_tab)
        sheet.updated_at = timezone.now()
        sheet.save(update_fields=['sheet_tab', 'name', 'updated_at'])
        moved += 1
    return moved


def relabel_batch_block(session, round_pos, batch, old_day, new_day, service=None):
    """Rewrite the dated header and "Ngày thi" cells of one batch block on every tab of the session.

    Returns the number of cells written. Only the block "VÒNG round_pos · ĐỢT batch"
    whose label carries the old day changes; every other cell stays.
    """
    from authentication.models import SystemConfig
    from integrations.google_sheets import build_sheets_service, extract_spreadsheet_id

    from .management.commands.expand_session_sheet_batches import tab_sheets
    from .partner_contact_sync import _single_worker
    from .sheet_scheduler import scan_sheet_changes
    from .sync import (ROUND_TEMPLATE_FIELD_ORDER, _column_name, _output_sheet_target, _sheet_range_title, clean_txt,
                       exam_day, header_round_blocks, merged_headers, sheet_values_fingerprint, tab_content_fingerprint)

    if service is None:
        config = SystemConfig.objects.filter(key='main').first()
        service = build_sheets_service(config.last_google_access_token if config else None, (config.data if config else {}) or {})
    old, new = date.fromisoformat(old_day), date.fromisoformat(new_day)
    old_label, new_label = old.strftime('%d/%m/%Y'), new.strftime('%d/%m/%Y')
    written = 0
    with _single_worker():
        # Only the session's khảo thí tabs; room files and registration sources have no round blocks.
        for sheet in [item for item in tab_sheets(session) if item.stage == 'session-output']:
            try:
                target = _output_sheet_target(sheet, service)
            except ValueError:
                continue
            # Edits typed on the tab reach the web before the web writes it (AGENTS.md).
            scan_sheet_changes(sheets=[sheet])
            spreadsheet_id = extract_spreadsheet_id(sheet.url)
            range_title = _sheet_range_title(target['title'])
            grid = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id, range=f'{range_title}!A1:ZZ').execute(num_retries=6).get('values', [])
            if len(grid) < 2:
                continue
            updates = []
            for number, block_batch, group, fields, day in header_round_blocks(merged_headers(grid, 1)):
                if number != round_pos or block_batch != batch or day != old:
                    continue
                start = fields.get(ROUND_TEMPLATE_FIELD_ORDER[0])
                label_column = next((column for column in range(start, -1, -1)
                                     if column < len(grid[0]) and clean_txt(grid[0][column])), None)
                if label_column is not None and old_label in grid[0][label_column]:
                    updates.append((0, label_column, grid[0][label_column].replace(old_label, new_label)))
                date_column = fields.get('date')
                for row_index, row in enumerate(grid[2:], start=2):
                    if date_column is not None and date_column < len(row) and exam_day(row[date_column]) == old:
                        updates.append((row_index, date_column, new_label))
            if not updates:
                continue
            service.spreadsheets().values().batchUpdate(spreadsheetId=spreadsheet_id, body={
                'valueInputOption': 'RAW',
                'data': [{'range': f'{range_title}!{_column_name(column)}{row + 1}', 'values': [[value]]} for row, column, value in updates],
            }).execute(num_retries=6)
            written += len(updates)
            # The scanner must not take the web's own write for a person's edit.
            data_rows = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id, range=f'{range_title}!A3:ZZ').execute(num_retries=6).get('values', [])
            content = sheet_values_fingerprint(data_rows)
            try:
                observed = tab_content_fingerprint(sheet)
            except Exception:  # the content fingerprint still marks the write as the web's
                observed = ''
            for linked in ExaminationSheet.objects.filter(session_id=session.pk).exclude(url=''):
                if (extract_spreadsheet_id(linked.url), clean_txt(linked.sheet_tab)) == (spreadsheet_id, clean_txt(sheet.sheet_tab)):
                    linked.last_content_fingerprint = content
                    fields = ['last_content_fingerprint', 'updated_at']
                    if observed:
                        linked.last_observed_fingerprint = observed
                        fields.append('last_observed_fingerprint')
                    linked.save(update_fields=fields)
    return written


def sheet_followup(session_id, round_pos, batch, old_day, new_day, candidate_ids):
    """After the move is saved: relabel the batch block, then queue the candidates' rows."""
    from .models import ExamSession
    from .candidate_sheet_queue import enqueue_candidate
    from .session_sheet_queue import enqueue_session_candidate
    from .views import append_audit

    session = ExamSession.objects.filter(pk=session_id).first()
    try:
        if session and batch:
            relabel_batch_block(session, round_pos, batch, old_day, new_day)
    except Exception as exc:  # the web keeps the new date; the log says what is left to do
        logger.exception('Calendar move: relabel of %s failed', session_id)
        old_label = date.fromisoformat(old_day).strftime('%d/%m/%Y')
        new_label = date.fromisoformat(new_day).strftime('%d/%m/%Y')
        append_audit(f'session-{session_id}', f'Chưa đổi được tiêu đề khối VÒNG {round_pos} · ĐỢT {batch} trên tab Sheet '
                                              f'từ {old_label} sang {new_label} ({exc}). Cần sửa tay ngày trên tiêu đề khối.', system=True)
    finally:
        for candidate_id in candidate_ids:
            enqueue_candidate(candidate_id)
            enqueue_session_candidate(candidate_id, session_id)


def start_sheet_followup(**kwargs):
    """Run ``sheet_followup`` off the request: the Sheet writer lock may be busy for a while."""
    def run():
        close_old_connections()
        try:
            sheet_followup(**kwargs)
        finally:
            connection.close()
    threading.Thread(target=run, name='exam-calendar-move', daemon=True).start()
