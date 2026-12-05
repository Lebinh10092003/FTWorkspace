"""Room output Sheet: one tab per exam room, written one way from the web.

A separate file (stage ``room-output``) that can be shared with invigilators
and schools. Each tab holds the room's time, link and invigilators, then its
candidates with contact details, attendance, notes, the Quilgo submission time and
the score (chốt 05/12/2026). Nothing is read back. Only the A:N block of each tab is
written, so columns people add on the right stay; tabs of rooms that no longer exist
are removed.

A session may have one file per đợt (``sheet_tab`` holds that đợt's exam date,
chốt 04/12/2026). The file without a date holds the đợt that have no file of
their own. One file failing never stops the others.
"""
import hashlib
import json
import logging
import re

from django.db.models import Count
from django.utils import timezone

from .models import ExaminationSheet, ExamInvigilationShift, ExamRoom, ExamSession, RoundResult

logger = logging.getLogger(__name__)

HEADER = ['STT', 'SBD', 'Mã FT', 'Họ và tên', 'Ngày sinh', 'Lớp', 'Trường', 'Số điện thoại', 'Email', 'Phụ huynh', 'Điểm danh', 'Ghi chú',
          'Bài nộp', 'Điểm']
LAST_COLUMN = 'N'  # column of the last HEADER cell
HEADER_ROW = 6
OVERVIEW = 'Danh sách phòng'
OVERVIEW_HEADER = ['Ca', 'Ngày thi', 'Giờ thi', 'Phòng', 'Link phòng thi', 'Giám thị', 'Số thí sinh', 'Tab danh sách']


def _date(value):
    match = re.match(r'^(\d{4})-(\d{2})-(\d{2})$', str(value or ''))
    return f'{match[3]}/{match[2]}/{match[1]}' if match else str(value or '')


def _submission_text(submissions):
    """'Đã nộp 09:47', or '(email chung)' when the e-mail belongs to several candidates."""
    if not submissions:
        return ''
    from .models import QuilgoSubmission
    latest = max(submissions, key=lambda s: s.submitted_at or s.received_at)
    when = timezone.localtime(latest.submitted_at or latest.received_at).strftime('%H:%M')
    return f'Đã nộp {when}' + (' (email chung)' if latest.status == QuilgoSubmission.STATUS_AMBIGUOUS else '')


def _tab_title(text):
    return re.sub(r"[\[\]\*\?:/\\']", ' ', text).strip()[:95]


def _slots(session):
    rounds = [item for item in (session.rounds or []) if isinstance(item, dict)]
    return rounds, {str(slot.get('id')): (index, slot) for item in rounds for index, slot in enumerate(item.get('slots') or []) if isinstance(slot, dict)}


def room_exam_date(room, slots):
    """The đợt (exam date) a room belongs to: its slot's date, else its candidates' date."""
    date = str(slots.get(room.occurrence_id, (0, {}))[1].get('date') or '')
    if not date:
        date = str(RoundResult.objects.filter(exam_room=room).exclude(exam_date='').values_list('exam_date', flat=True).first() or '')
    return date[:10]


def batch_dates(session):
    """Exam dates of the session's đợt, in order, for choosing a per-đợt room file."""
    dates = []
    for item in _slots(session)[0]:
        for slot in item.get('slots') or []:
            date = str((slot or {}).get('date') or '')[:10] if isinstance(slot, dict) else ''
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) and date not in dates:
                dates.append(date)
    return dates


def room_sheets(session_id):
    return list(ExaminationSheet.objects.filter(session_id=session_id, stage='room-output').exclude(url='').order_by('sheet_tab', 'created_at'))


def room_tabs(session, only_date='', skip_dates=()):
    """[(title, values)] in round, batch and room order; the room overview comes first.

    ``only_date`` keeps the rooms of one đợt; ``skip_dates`` leaves out đợt written to their own file."""
    rounds, slots = _slots(session)
    round_order = {str(item.get('id')): index for index, item in enumerate(rounds)}
    rooms = list(ExamRoom.objects.filter(session=session).annotate(seated=Count('assignments')).filter(seated__gt=0))
    if only_date or skip_dates:
        rooms = [room for room in rooms if (room_exam_date(room, slots) == only_date if only_date else room_exam_date(room, slots) not in skip_dates)]
    # Rooms read in their number order (Phòng thi 01, 02…) within each round and ca.
    rooms.sort(key=lambda room: (round_order.get(room.round_id, 99), slots.get(room.occurrence_id, (99, {}))[0],
                                 [int(part) if part.isdigit() else part for part in re.split(r'(\d+)', room.room_number or '')], room.position))
    several_rounds = len({room.round_id for room in rooms}) > 1
    tabs, overview = [], []
    for room in rooms:
        slot = slots.get(room.occurrence_id, (0, {}))[1]
        results = list(RoundResult.objects.filter(exam_room=room).select_related('participation__candidate').order_by('sbd', 'participation__candidate__name'))
        from .quilgo import submissions_by_result
        submitted = submissions_by_result(results)
        first = results[0] if results else None
        batch = str(slot.get('label') or '').strip() or (first.time_slot if first else '') or 'Ca thi'
        time_text = (first.time_slot if first and first.time_slot else str(slot.get('time') or ''))
        date_text = _date(first.exam_date if first and first.exam_date else slot.get('date'))
        shifts = list(ExamInvigilationShift.objects.filter(exam_room=room, enabled=True).prefetch_related('invigilators'))
        # Staff with a Workspace account and invigilators who use a guest link.
        invigilators = sorted({profile.name or profile.email for shift in shifts for profile in shift.invigilators.all()}
                              | {shift.guest_name.strip() for shift in shifts if (shift.guest_name or '').strip()})
        title = _tab_title(f"{(room.round_name + ' - ') if several_rounds else ''}{batch} - {room.label}")
        values = [
            [f'{session.code} · {room.round_name} · {batch}' + (f' ({time_text})' if time_text else '') + (f' · {date_text}' if date_text else '')],
            [f'Phòng: {room.label}', room.link or room.exam_link or room.location],
            [f'Giám thị: {", ".join(invigilators) or "chưa phân công"}'],
            [f'Số thí sinh: {len(results)}'],
            [],
            HEADER,
        ]
        for index, result in enumerate(results, 1):
            candidate = result.participation.candidate
            values.append([index, result.sbd, candidate.code, candidate.name, _date(candidate.birth_date), candidate.class_name,
                           candidate.school, candidate.phone, candidate.email, candidate.parent,
                           result.attendance or 'Chưa điểm danh', result.note,
                           _submission_text(submitted.get(result.pk, [])), result.score])
        tabs.append((title, values))
        overview.append([batch, date_text, time_text, room.label, room.link or room.exam_link or room.location,
                         ', '.join(invigilators) or 'chưa phân công', len(results), title])
    if not tabs:
        return []
    total = sum(row[6] for row in overview)
    return [(OVERVIEW, [[f'{session.code} · Danh sách phòng thi · {len(overview)} phòng · {total} thí sinh'], [], OVERVIEW_HEADER, *overview])] + tabs


def export_room_sheet(session_id, force=False):
    """Write every room file of the session. A failing file keeps its error and stays
    queued; the other files are still written, then the first error is raised."""
    sheets = room_sheets(session_id)
    session = ExamSession.objects.filter(pk=session_id).first()
    if not sheets or not session:
        return None
    dedicated = {sheet.sheet_tab for sheet in sheets if sheet.sheet_tab}
    results, errors = [], []
    for sheet in sheets:
        try:
            tabs = room_tabs(session, only_date=sheet.sheet_tab, skip_dates=() if sheet.sheet_tab else dedicated)
            results.append(_export_file(sheet, session, tabs, force))
        except Exception as exc:
            logger.warning('Không ghi được Sheet phân phòng %s của %s: %s', sheet.pk, session_id, exc)
            ExaminationSheet.objects.filter(pk=sheet.pk).update(last_error=str(exc)[:1000], updated_at=timezone.now())
            errors.append(exc)
    if errors:
        raise errors[0]
    return results[0] if len(results) == 1 else {'files': results}


def _export_file(sheet, session, tabs, force=False):
    from integrations.google_sheets import extract_spreadsheet_id
    from .invigilation import sheet_service
    fingerprint = hashlib.sha256(json.dumps(tabs, ensure_ascii=False, default=str).encode()).hexdigest()
    if not force and fingerprint == sheet.last_content_fingerprint:
        return {'tabs': len(tabs), 'unchanged': True}
    sid = extract_spreadsheet_id(sheet.url)
    service = sheet_service()
    existing = {item['properties']['title']: item['properties']['sheetId'] for item in
                service.spreadsheets().get(spreadsheetId=sid, fields='sheets(properties(title,sheetId))').execute()['sheets']}
    wanted = [title for title, _ in tabs]
    created = [title for title in wanted if title not in existing]
    requests = [{'addSheet': {'properties': {'title': title, 'gridProperties': {'frozenRowCount': HEADER_ROW}}}} if title != OVERVIEW
                else {'addSheet': {'properties': {'title': title, 'index': 0, 'gridProperties': {'frozenRowCount': 3}}}} for title in created]
    # Tabs this export made for rooms that are gone (same header row) are removed.
    stale = []
    for title, sheet_id in existing.items():
        if title in wanted:
            continue
        head = service.spreadsheets().values().get(spreadsheetId=sid, range=f"'{title}'!A{HEADER_ROW}:{LAST_COLUMN}{HEADER_ROW}").execute().get('values', [])
        if head and head[0][:12] == HEADER[:12]:  # tabs written before the Quilgo columns too
            stale.append(sheet_id)
    if len(existing) + len(created) - len(stale) < 1:
        stale = stale[1:]  # a spreadsheet must keep one tab
    requests += [{'deleteSheet': {'sheetId': sheet_id}} for sheet_id in stale]
    if requests:
        reply = service.spreadsheets().batchUpdate(spreadsheetId=sid, body={'requests': requests}).execute()
        for answer in reply.get('replies', []):
            props = (answer.get('addSheet') or {}).get('properties')
            if props:
                existing[props['title']] = props['sheetId']
    stamp = timezone.localtime().strftime('%H:%M %d/%m/%Y')
    data, clears = [], []
    for title, values in tabs:
        values = [list(row) for row in values]
        if title == OVERVIEW:
            values[1] = [f'Cập nhật {stamp}']
        else:
            values[3] = [f'{values[3][0]} · Cập nhật {stamp}']
        data.append({'range': f"'{title}'!A1:{LAST_COLUMN}{len(values)}", 'values': [row + [''] * (len(HEADER) - len(row)) for row in values]})
        clears.append(f"'{title}'!A{len(values) + 1}:{LAST_COLUMN}2000")
    if data:
        service.spreadsheets().values().batchUpdate(spreadsheetId=sid, body={'valueInputOption': 'RAW', 'data': data}).execute()
        service.spreadsheets().values().batchClear(spreadsheetId=sid, body={'ranges': clears}).execute()
    if created:
        fmt = []
        for title in created:
            sheet_id = existing[title]
            fmt += [
                {'repeatCell': {'range': {'sheetId': sheet_id, 'startRowIndex': 0, 'endRowIndex': 1}, 'cell': {'userEnteredFormat': {'textFormat': {'bold': True, 'fontSize': 12}}}, 'fields': 'userEnteredFormat.textFormat'}},
                {'repeatCell': {'range': {'sheetId': sheet_id, 'startRowIndex': (2 if title == OVERVIEW else HEADER_ROW - 1), 'endRowIndex': (3 if title == OVERVIEW else HEADER_ROW)}, 'cell': {'userEnteredFormat': {'textFormat': {'bold': True}, 'backgroundColor': {'red': 0.9, 'green': 0.94, 'blue': 1}}}, 'fields': 'userEnteredFormat(textFormat,backgroundColor)'}},
                {'updateDimensionProperties': {'range': {'sheetId': sheet_id, 'dimension': 'COLUMNS', 'startIndex': 3, 'endIndex': 4}, 'properties': {'pixelSize': 200}, 'fields': 'pixelSize'}},
                {'updateDimensionProperties': {'range': {'sheetId': sheet_id, 'dimension': 'COLUMNS', 'startIndex': 6, 'endIndex': 9}, 'properties': {'pixelSize': 170}, 'fields': 'pixelSize'}},
            ]
        service.spreadsheets().batchUpdate(spreadsheetId=sid, body={'requests': fmt}).execute()
    ExaminationSheet.objects.filter(pk=sheet.pk).update(last_content_fingerprint=fingerprint, last_export_at=timezone.now(), last_error='', updated_at=timezone.now())
    return {'tabs': len(tabs), 'created': len(created), 'removed': len(stale)}


def mark_room_sheet_dirty(session_id):
    """Queue a room Sheet rewrite (attendance, notes, Quilgo submissions). A blank fingerprint never
    matches, so the next queue run writes the file; a failed write stays queued."""
    return ExaminationSheet.objects.filter(session_id=session_id, stage='room-output').exclude(url='').update(
        last_content_fingerprint='')


def drain_room_sheets():
    """Write every queued room Sheet. One file failing never blocks the others."""
    summary = {'synced': 0, 'failed': 0}
    session_ids = ExaminationSheet.objects.filter(stage='room-output', last_content_fingerprint='').exclude(
        url='').values_list('session_id', flat=True).distinct()
    for session_id in list(session_ids):
        summary['synced' if refresh_room_sheet_safely(session_id) is not None else 'failed'] += 1
    return summary


def refresh_room_sheet_safely(session_id):
    """Never lets the room Sheet block the queue or a save; the error is kept on the source."""
    try:
        return export_room_sheet(session_id)
    except Exception as exc:
        # The failing file already holds its own error (export_room_sheet).
        logger.warning('Không ghi được Sheet phân phòng của %s: %s', session_id, exc)
        return None
