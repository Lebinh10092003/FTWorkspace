import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count

from examination.candidate_sheet_queue import drain_candidate_sheet_queue
from examination.candidate_roster_sync import LAYOUT_VERSION, SYNC_CONFIG_KEY, audit_candidate_roster, sync_candidate_roster
from authentication.models import SystemConfig
from examination.session_sheet_queue import drain_session_sheet_queue
from examination.invigilation import auto_mark_absent, drain_invigilation_sheet_queue
from examination.room_sheet import drain_room_sheets
from examination.models import CandidateSheetOutbox, ExaminationSheet, ExamInvigilationShift, SessionSheetOutbox
from examination.public_registration_sheet import sync_pending

# Extra passes when saves arrive while a run is busy (a burst of attendance or
# Quilgo submissions); anything left is picked up by the per-minute timer.
MAX_PASSES = 3


@contextmanager
def queue_command_lock():
    """True when this process may drain the queue, False when another run already does.

    Every save launches this command; during a burst (many invigilators marking
    attendance, many submissions at the end of a shift) the later launches used
    to wait on the Sheet locks and pile up in memory. They now exit at once: the
    running worker takes the new jobs on its next pass, or the per-minute timer
    does (chốt 05/12/2026)."""
    if os.name == 'nt':
        yield True
        return
    import fcntl

    path = Path(tempfile.gettempdir()) / 'ft-workspace-examination-queue-command.lock'
    with path.open('w') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def fresh_work():
    """Jobs queued and never tried yet, i.e. saved while the previous pass ran."""
    return (CandidateSheetOutbox.objects.filter(attempts=0).exists()
            or SessionSheetOutbox.objects.filter(attempts=0).exists()
            or ExaminationSheet.objects.filter(stage='room-output', last_content_fingerprint='').exclude(url='').exists()
            or ExamInvigilationShift.objects.exclude(pending_sheet_rows={}).exists())


class Command(BaseCommand):
    help = 'Drain pending candidate exports to the shared Google Sheet.'

    def add_arguments(self, parser):
        parser.add_argument('--audit-only', action='store_true')
        parser.add_argument('--verify-roster', action='store_true')

    def drain_once(self, results, errors):
        try:
            # 15 minutes into a duty, unmarked candidates become "Vắng" (before the Sheet queue runs).
            results['autoAbsent'] = auto_mark_absent()
        except Exception as exc:
            results['autoAbsent'] = {'error': str(exc)}
        try:
            results['roomSheets'] = drain_room_sheets()
        except Exception as exc:
            results['roomSheets'] = {'failed': 1, 'error': str(exc)}
        try:
            results['invigilation'] = drain_invigilation_sheet_queue()
        except Exception as exc:
            results['invigilation'] = {'failed': 1, 'error': str(exc)}
        try:
            config = SystemConfig.objects.filter(key=SYNC_CONFIG_KEY).first()
            if not config or (config.data or {}).get('layoutVersion') != LAYOUT_VERSION:
                results['roster'] = sync_candidate_roster(force=True)
            results['contacts'] = drain_candidate_sheet_queue()
        except Exception as exc:
            errors.append(str(exc))
        results['sessions'] = drain_session_sheet_queue()
        results['registrationRefresh'] = sync_pending(refresh_only=True)

    def handle(self, *args, **options):
        results = {}
        errors = []
        if not options['audit_only']:
            with queue_command_lock() as acquired:
                if not acquired:
                    self.stdout.write(json.dumps({'status': 'busy'}))
                    return
                for number in range(1, MAX_PASSES + 1):
                    results['passes'] = number
                    self.drain_once(results, errors)
                    if not fresh_work():
                        break
        if options['verify_roster']:
            results['rosterAudit'] = audit_candidate_roster()
        results['remaining'] = {
            'contacts': CandidateSheetOutbox.objects.count(),
            'sessions': SessionSheetOutbox.objects.count(),
            'bySession': list(SessionSheetOutbox.objects.values('session_id').annotate(jobs=Count('pk')).order_by('session_id')),
        }
        self.stdout.write(json.dumps(results, ensure_ascii=False))
        if errors or results.get('sessions', {}).get('failed') or results.get('registrationRefresh', {}).get('failed'):
            raise CommandError('; '.join(errors) or 'Session Sheet queue has failed jobs; retained for retry.')
