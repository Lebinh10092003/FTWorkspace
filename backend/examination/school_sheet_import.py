"""Import a Google Sheet that gathers several school lists, one school per tab.

Each school sends its own Excel file; Khảo thí pastes every file as a tab of
one shared Sheet to follow registrations online. This is a one-off import from
Sheet to web: nothing is written back to the Sheet and nothing is polled. Each
tab goes through the same reader and plan as an uploaded school Excel file.
"""
import re

from django.core.cache import caches
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from authentication.models import SystemConfig
from authentication.permissions import IsAuthenticated
from integrations.google_sheets import _service_account_info, build_google_credentials, extract_spreadsheet_id
from .school_import import inspect_workbook, run_school_import

DRIVE_READONLY_SCOPE = 'https://www.googleapis.com/auth/drive.readonly'
SHEET_MIME = 'application/vnd.google-apps.spreadsheet'
XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
CACHE_SECONDS = 30 * 60


def spreadsheet_id_from(value):
    value = str(value or '').strip()
    # A Sheet link, or an .xlsx stored on Drive (".../file/d/<id>/view").
    match = re.search(r'/d/([a-zA-Z0-9_-]{20,})', value)
    return match.group(1) if match else extract_spreadsheet_id(value)


def _google_config():
    main = SystemConfig.objects.filter(key='main').first()
    return (main.data if main else {}) or {}


def download_spreadsheet(spreadsheet_id):
    """Return (title, xlsx bytes) of a Google Sheet, or of an .xlsx file kept on Drive."""
    config = _google_config()
    credentials = build_google_credentials(None, config, scopes=[DRIVE_READONLY_SCOPE])
    service = build('drive', 'v3', credentials=credentials, cache_discovery=False)
    try:
        meta = service.files().get(fileId=spreadsheet_id, fields='name,mimeType', supportsAllDrives=True).execute()
        if meta.get('mimeType') == SHEET_MIME:
            content = service.files().export(fileId=spreadsheet_id, mimeType=XLSX_MIME).execute()
        elif meta.get('mimeType') == XLSX_MIME:
            content = service.files().get_media(fileId=spreadsheet_id, supportsAllDrives=True).execute()
        else:
            raise ValueError('Link không phải Google Sheet hoặc file .xlsx.')
    except HttpError as exc:
        status = getattr(exc.resp, 'status', 0)
        if status in (403, 404):
            email = (_service_account_info(config) or {}).get('client_email', '')
            share = f' Hãy chia sẻ quyền xem cho {email}.' if email else ''
            raise ValueError('Web không mở được Sheet này.' + share) from exc
        if 'exportSizeLimitExceeded' in str(exc):
            raise ValueError('Sheet quá lớn để đọc một lần (giới hạn 10 MB).') from exc
        raise ValueError('Google Drive đang lỗi, hãy thử lại sau ít phút.') from exc
    return meta.get('name') or '', content


def _cache_key(request, spreadsheet_id):
    return f'school-sheet:{getattr(request.user, "pk", "")}:{spreadsheet_id}'


def sheet_cache():
    # On disk, so every server process reuses the same export: each re-check
    # of a frame (choosing a profile, a year…) must not download the Sheet again.
    return caches['school_sheet']


def load_spreadsheet(request, spreadsheet_id, fresh=False):
    """Read the Sheet once per preview session; the commit always reads it again."""
    cache = sheet_cache()
    key = _cache_key(request, spreadsheet_id)
    cached = None if fresh else cache.get(key)
    if cached:
        return cached
    title, content = download_spreadsheet(spreadsheet_id)
    cache.set(key, (title, content), CACHE_SECONDS)
    return title, content


@api_view(['POST'])
@parser_classes([JSONParser])
@permission_classes([IsAuthenticated])
def school_sheet_import(request):
    options = request.data if isinstance(request.data, dict) else {}
    spreadsheet_id = spreadsheet_id_from(options.get('url'))
    if not spreadsheet_id:
        return Response({'error': 'Dán link Google Sheet (docs.google.com/spreadsheets/d/…).'}, status=400)
    action = str(options.get('action') or '')
    try:
        if action == 'tabs':
            title, content = load_spreadsheet(request, spreadsheet_id, fresh=True)
            return Response({'spreadsheetId': spreadsheet_id, 'title': title, 'tabs': inspect_workbook(content)})
        if action not in {'preview', 'commit'}:
            raise ValueError('Thao tác nhập không hợp lệ.')
        sheet = str(options.get('sheet') or '')
        if not sheet:
            raise ValueError('Chọn tab của trường cần nhập.')
        source = {}

        def content():
            source['title'], data = load_spreadsheet(request, spreadsheet_id, fresh=action == 'commit')
            return data
    except ValueError as exc:
        return Response({'error': str(exc)}, status=400)
    plan_options = {key: value for key, value in options.items() if key != 'url'} | {'sheet': sheet, 'schoolFromTab': True}
    return run_school_import(content, plan_options, request, lambda: f'Google Sheet {source.get("title") or spreadsheet_id} · tab {sheet}')
