#!/usr/bin/env bash
set -Eeuo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$PROJECT_DIR/.venv"
PYTHON_BIN="${PYTHON_BIN:-python3}"
SERVICE_NAME="${SERVICE_NAME:-workspace-django.service}"
SYNC_SERVICE_NAME="${SYNC_SERVICE_NAME:-workspace-social-sync.service}"
SYNC_TIMER_NAME="${SYNC_TIMER_NAME:-workspace-social-sync.timer}"
TRAINING_COMPLETION_SERVICE_NAME="${TRAINING_COMPLETION_SERVICE_NAME:-workspace-training-completion.service}"
TRAINING_COMPLETION_TIMER_NAME="${TRAINING_COMPLETION_TIMER_NAME:-workspace-training-completion.timer}"
ASSESSMENT_LIFECYCLE_SERVICE_NAME="${ASSESSMENT_LIFECYCLE_SERVICE_NAME:-workspace-assessment-lifecycle.service}"
ASSESSMENT_LIFECYCLE_TIMER_NAME="${ASSESSMENT_LIFECYCLE_TIMER_NAME:-workspace-assessment-lifecycle.timer}"
ASSESSMENT_CLOSING_SERVICE_NAME="${ASSESSMENT_CLOSING_SERVICE_NAME:-workspace-assessment-closing.service}"
EXAM_SHEET_IMPORT_SERVICE_NAME="${EXAM_SHEET_IMPORT_SERVICE_NAME:-workspace-examination-sheet-import.service}"
EXAM_SHEET_IMPORT_TIMER_NAME="${EXAM_SHEET_IMPORT_TIMER_NAME:-workspace-examination-sheet-import.timer}"
EXAM_SHEET_EXPORT_SERVICE_NAME="${EXAM_SHEET_EXPORT_SERVICE_NAME:-workspace-examination-sheet-export.service}"
EXAM_SHEET_EXPORT_TIMER_NAME="${EXAM_SHEET_EXPORT_TIMER_NAME:-workspace-examination-sheet-export.timer}"
EXAM_SHEET_SCAN_SERVICE_NAME="${EXAM_SHEET_SCAN_SERVICE_NAME:-workspace-examination-sheet-scan.service}"
EXAM_SHEET_SCAN_TIMER_NAME="${EXAM_SHEET_SCAN_TIMER_NAME:-workspace-examination-sheet-scan.timer}"
DB_BACKUP_SERVICE_NAME="${DB_BACKUP_SERVICE_NAME:-workspace-db-backup.service}"
DB_BACKUP_TIMER_NAME="${DB_BACKUP_TIMER_NAME:-workspace-db-backup.timer}"
WEEKLY_REPORT_SERVICE_NAME="${WEEKLY_REPORT_SERVICE_NAME:-workspace-weekly-report.service}"
WEEKLY_REPORT_TIMER_NAME="${WEEKLY_REPORT_TIMER_NAME:-workspace-weekly-report.timer}"
WEEKLY_REPORT_AUTO_SERVICE_NAME="${WEEKLY_REPORT_AUTO_SERVICE_NAME:-workspace-weekly-report-auto.service}"
WEEKLY_REPORT_AUTO_TIMER_NAME="${WEEKLY_REPORT_AUTO_TIMER_NAME:-workspace-weekly-report-auto.timer}"
WEEKLY_SUPPLEMENT_CLEANUP_SERVICE_NAME="${WEEKLY_SUPPLEMENT_CLEANUP_SERVICE_NAME:-workspace-weekly-supplement-cleanup.service}"
WEEKLY_SUPPLEMENT_CLEANUP_TIMER_NAME="${WEEKLY_SUPPLEMENT_CLEANUP_TIMER_NAME:-workspace-weekly-supplement-cleanup.timer}"
WEEKLY_REPORT_DRIVE_SERVICE_NAME="${WEEKLY_REPORT_DRIVE_SERVICE_NAME:-workspace-weekly-report-drive.service}"
WEEKLY_REPORT_DRIVE_TIMER_NAME="${WEEKLY_REPORT_DRIVE_TIMER_NAME:-workspace-weekly-report-drive.timer}"
SCHEDULED_POSTS_SERVICE_NAME="${SCHEDULED_POSTS_SERVICE_NAME:-workspace-scheduled-posts.service}"
SCHEDULED_POSTS_TIMER_NAME="${SCHEDULED_POSTS_TIMER_NAME:-workspace-scheduled-posts.timer}"
TECH_DISCOVERY_SERVICE_NAME="${TECH_DISCOVERY_SERVICE_NAME:-workspace-tech-discovery.service}"
TECH_DISCOVERY_TIMER_NAME="${TECH_DISCOVERY_TIMER_NAME:-workspace-tech-discovery.timer}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8001/api/health/}"
HEALTH_HOST="${HEALTH_HOST:-workspace.fermat.vn}"
HEALTH_RETRIES="${HEALTH_RETRIES:-30}"
HEALTH_DELAY_SECONDS="${HEALTH_DELAY_SECONDS:-1}"
WORKSPACE_DATA_DIR="${WORKSPACE_DATA_DIR:-/home/workspace/ft-workspace-data}"
export DJANGO_DB_PATH="${DJANGO_DB_PATH:-$WORKSPACE_DATA_DIR/workspace.sqlite3}"
DATABASE_BACKUP_DIR="${DATABASE_BACKUP_DIR:-$WORKSPACE_DATA_DIR/backups}"
DATABASE_BACKUP_KEEP="${DATABASE_BACKUP_KEEP:-14}"
LEGACY_DATABASE_PATH="$PROJECT_DIR/backend/db.sqlite3"

mkdir -p "$(dirname "$DJANGO_DB_PATH")" "$DATABASE_BACKUP_DIR"

cd "$PROJECT_DIR"
git pull --ff-only

if [ ! -x "$VENV_DIR/bin/python" ]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install -r backend/requirements.txt

# @assistant-ui kéo theo nanoid 6 (yêu cầu Node 22+). Báo sớm nếu máy build/deploy còn Node cũ.
NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
if [ "$NODE_MAJOR" -lt 22 ]; then
  echo "ERROR: Cần Node.js >= 22 để build frontend (hiện có: $(node -v 2>/dev/null || echo 'chưa cài Node')). Nâng Node trên máy build/deploy rồi chạy lại." >&2
  exit 1
fi

npm ci
VITE_API_URL=/api npm run build

sudo -n install -m 0644 nginx-workspace.conf /etc/nginx/sites-available/workspace.fermat.vn
sudo -n systemctl reload nginx

# On the first persistent deployment, freeze writes while the legacy database is
# copied. This prevents losing a configuration or token change made mid-deploy.
if [ ! -f "$DJANGO_DB_PATH" ] && [ -f "$LEGACY_DATABASE_PATH" ] && [ "$DJANGO_DB_PATH" != "$LEGACY_DATABASE_PATH" ]; then
  sudo systemctl stop "$SYNC_SERVICE_NAME" "$SYNC_TIMER_NAME" || true
  sudo systemctl stop "$SERVICE_NAME" || true
fi

(
  cd backend
  "$VENV_DIR/bin/python" manage.py backup_workspace_db --destination "$DATABASE_BACKUP_DIR" --keep "$DATABASE_BACKUP_KEEP"
  "$VENV_DIR/bin/python" manage.py migrate --noinput
  "$VENV_DIR/bin/python" manage.py init_fb_bots
  "$VENV_DIR/bin/python" manage.py collectstatic --noinput
)

sudo install -m 0644 workspace-django.service "/etc/systemd/system/$SERVICE_NAME"
sudo install -m 0644 workspace-social-sync.service "/etc/systemd/system/$SYNC_SERVICE_NAME"
sudo install -m 0644 workspace-social-sync.timer "/etc/systemd/system/$SYNC_TIMER_NAME"
sudo install -m 0644 workspace-schedule-sync.service /etc/systemd/system/workspace-schedule-sync.service
sudo install -m 0644 workspace-schedule-sync.timer /etc/systemd/system/workspace-schedule-sync.timer
sudo install -m 0644 workspace-examination-schedule.service /etc/systemd/system/workspace-examination-schedule.service
sudo install -m 0644 workspace-examination-schedule.timer /etc/systemd/system/workspace-examination-schedule.timer
sudo install -m 0644 workspace-training-completion.service "/etc/systemd/system/$TRAINING_COMPLETION_SERVICE_NAME"
sudo install -m 0644 workspace-training-completion.timer "/etc/systemd/system/$TRAINING_COMPLETION_TIMER_NAME"
sudo install -m 0644 workspace-assessment-lifecycle.service "/etc/systemd/system/$ASSESSMENT_LIFECYCLE_SERVICE_NAME"
sudo install -m 0644 workspace-assessment-lifecycle.timer "/etc/systemd/system/$ASSESSMENT_LIFECYCLE_TIMER_NAME"
sudo install -m 0644 workspace-assessment-closing.service "/etc/systemd/system/$ASSESSMENT_CLOSING_SERVICE_NAME"
sudo install -m 0644 workspace-examination-sheet-import.service "/etc/systemd/system/$EXAM_SHEET_IMPORT_SERVICE_NAME"
sudo install -m 0644 workspace-examination-sheet-import.timer "/etc/systemd/system/$EXAM_SHEET_IMPORT_TIMER_NAME"
sudo install -m 0644 workspace-examination-sheet-export.service "/etc/systemd/system/$EXAM_SHEET_EXPORT_SERVICE_NAME"
sudo install -m 0644 workspace-examination-sheet-export.timer "/etc/systemd/system/$EXAM_SHEET_EXPORT_TIMER_NAME"
sudo install -m 0644 workspace-examination-sheet-scan.service "/etc/systemd/system/$EXAM_SHEET_SCAN_SERVICE_NAME"
sudo install -m 0644 workspace-examination-sheet-scan.timer "/etc/systemd/system/$EXAM_SHEET_SCAN_TIMER_NAME"
sudo install -m 0644 workspace-examination-partner-contacts.service /etc/systemd/system/workspace-examination-partner-contacts.service
sudo install -m 0644 workspace-examination-partner-contacts.timer /etc/systemd/system/workspace-examination-partner-contacts.timer
sudo install -m 0644 workspace-examination-candidate-queue.service /etc/systemd/system/workspace-examination-candidate-queue.service
sudo install -m 0644 workspace-examination-candidate-queue.timer /etc/systemd/system/workspace-examination-candidate-queue.timer
sudo install -m 0644 workspace-db-backup.service "/etc/systemd/system/$DB_BACKUP_SERVICE_NAME"
sudo install -m 0644 workspace-db-backup.timer "/etc/systemd/system/$DB_BACKUP_TIMER_NAME"
sudo install -m 0644 workspace-weekly-report.service "/etc/systemd/system/$WEEKLY_REPORT_SERVICE_NAME"
sudo install -m 0644 workspace-weekly-report.timer "/etc/systemd/system/$WEEKLY_REPORT_TIMER_NAME"
sudo install -m 0644 workspace-weekly-report-auto.service "/etc/systemd/system/$WEEKLY_REPORT_AUTO_SERVICE_NAME"
sudo install -m 0644 workspace-weekly-report-auto.timer "/etc/systemd/system/$WEEKLY_REPORT_AUTO_TIMER_NAME"
sudo install -m 0644 workspace-weekly-supplement-cleanup.service "/etc/systemd/system/$WEEKLY_SUPPLEMENT_CLEANUP_SERVICE_NAME"
sudo install -m 0644 workspace-weekly-supplement-cleanup.timer "/etc/systemd/system/$WEEKLY_SUPPLEMENT_CLEANUP_TIMER_NAME"
sudo install -m 0644 workspace-weekly-report-drive.service "/etc/systemd/system/$WEEKLY_REPORT_DRIVE_SERVICE_NAME"
sudo install -m 0644 workspace-weekly-report-drive.timer "/etc/systemd/system/$WEEKLY_REPORT_DRIVE_TIMER_NAME"
sudo install -m 0644 workspace-weekly-report-autosave.service /etc/systemd/system/workspace-weekly-report-autosave.service
sudo install -m 0644 workspace-weekly-report-autosave.timer /etc/systemd/system/workspace-weekly-report-autosave.timer
sudo install -m 0644 workspace-khaothi-report.service /etc/systemd/system/workspace-khaothi-report.service
sudo install -m 0644 workspace-khaothi-report.timer /etc/systemd/system/workspace-khaothi-report.timer
sudo install -m 0644 workspace-gmail-sync.service /etc/systemd/system/workspace-gmail-sync.service
sudo install -m 0644 workspace-gmail-sync.timer /etc/systemd/system/workspace-gmail-sync.timer
sudo install -m 0644 workspace-gmail-morning-scan.service /etc/systemd/system/workspace-gmail-morning-scan.service
sudo install -m 0644 workspace-gmail-morning-scan.timer /etc/systemd/system/workspace-gmail-morning-scan.timer
sudo install -m 0644 workspace-gmail-cleanup.service /etc/systemd/system/workspace-gmail-cleanup.service
sudo install -m 0644 workspace-gmail-cleanup.timer /etc/systemd/system/workspace-gmail-cleanup.timer
sudo install -m 0644 workspace-scheduled-posts.service "/etc/systemd/system/$SCHEDULED_POSTS_SERVICE_NAME"
sudo install -m 0644 workspace-scheduled-posts.timer "/etc/systemd/system/$SCHEDULED_POSTS_TIMER_NAME"
sudo install -m 0644 workspace-zalo-work-reminders.service /etc/systemd/system/workspace-zalo-work-reminders.service
sudo install -m 0644 workspace-zalo-work-reminders.timer /etc/systemd/system/workspace-zalo-work-reminders.timer
sudo install -m 0644 workspace-tech-discovery.service "/etc/systemd/system/$TECH_DISCOVERY_SERVICE_NAME"
sudo install -m 0644 workspace-tech-discovery.timer "/etc/systemd/system/$TECH_DISCOVERY_TIMER_NAME"
sudo systemctl daemon-reload
sudo systemctl disable --now workspace-assessment-closing.timer 2>/dev/null || true
sudo systemctl enable --now workspace-schedule-sync.timer
sudo systemctl enable --now workspace-examination-schedule.timer
sudo systemctl enable "$SERVICE_NAME"
sudo systemctl enable --now "$SYNC_TIMER_NAME"
sudo systemctl enable --now "$TRAINING_COMPLETION_TIMER_NAME"
sudo systemctl enable --now "$ASSESSMENT_LIFECYCLE_TIMER_NAME"
sudo systemctl enable "$ASSESSMENT_CLOSING_SERVICE_NAME"
# Sheet edits are imported by the Apps Script webhook plus a 3x/day fallback scan; avoid a second schedule.
sudo systemctl disable --now "$EXAM_SHEET_IMPORT_TIMER_NAME"
sudo systemctl enable --now "$EXAM_SHEET_EXPORT_TIMER_NAME"
sudo systemctl enable "$EXAM_SHEET_SCAN_TIMER_NAME"
sudo systemctl restart "$EXAM_SHEET_SCAN_TIMER_NAME"
sudo systemctl show "$EXAM_SHEET_SCAN_TIMER_NAME" --property=TimersCalendar
sudo systemctl --no-pager list-timers "$EXAM_SHEET_SCAN_TIMER_NAME"
sudo systemctl enable --now workspace-examination-partner-contacts.timer
sudo systemctl enable --now workspace-examination-candidate-queue.timer
"$VENV_DIR/bin/python" backend/manage.py detach_training_calendars --apply
"$VENV_DIR/bin/python" backend/manage.py queue_examination_schedule_format
if ! "$VENV_DIR/bin/python" backend/manage.py sync_examination_partner_contacts; then
  echo "WARNING: Examination partner Sheet sync deferred to the retry timer." >&2
fi
if ! "$VENV_DIR/bin/python" backend/manage.py sync_examination_candidate_queue; then
  echo "WARNING: Candidate Sheet queue deferred to the retry timer." >&2
fi
sudo systemctl enable --now "$DB_BACKUP_TIMER_NAME"
# Đã tắt (17/12/2026): báo cáo tuần không còn tự đẩy gói Sheet / tự tạo; thay bằng nhắc popup 17:00 (workspace-weekly-report-drive).
sudo systemctl disable --now "$WEEKLY_REPORT_TIMER_NAME" || true
sudo systemctl disable --now "$WEEKLY_REPORT_AUTO_TIMER_NAME" || true
sudo systemctl enable --now "$WEEKLY_SUPPLEMENT_CLEANUP_TIMER_NAME"
sudo systemctl enable --now "$WEEKLY_REPORT_DRIVE_TIMER_NAME"
sudo systemctl enable --now workspace-weekly-report-autosave.timer
sudo systemctl enable --now workspace-khaothi-report.timer
sudo systemctl enable --now workspace-gmail-sync.timer
sudo systemctl enable --now workspace-gmail-morning-scan.timer
sudo systemctl enable --now workspace-gmail-cleanup.timer
sudo systemctl enable --now "$SCHEDULED_POSTS_TIMER_NAME"
sudo systemctl enable --now workspace-zalo-work-reminders.timer
sudo systemctl enable --now "$TECH_DISCOVERY_TIMER_NAME"
sudo systemctl restart "$SERVICE_NAME"
if systemctl list-unit-files workspace-ai-queue.service --no-legend | grep -q workspace-ai-queue; then
  # worker AI giữ mã cũ trong bộ nhớ; phải nạp lại sau mỗi lần triển khai (chỉ một worker)
  sudo systemctl restart workspace-ai-queue.service
fi
sudo systemctl start "$ASSESSMENT_LIFECYCLE_SERVICE_NAME"
sudo systemctl restart "$ASSESSMENT_CLOSING_SERVICE_NAME"
if ! sudo systemctl is-active --quiet "$ASSESSMENT_CLOSING_SERVICE_NAME"; then
  sudo systemctl --no-pager --full status "$ASSESSMENT_CLOSING_SERVICE_NAME" || true
  echo "ERROR: Assessment closing worker did not start." >&2
  exit 1
fi

for attempt in $(seq 1 "$HEALTH_RETRIES"); do
  if curl --fail --silent --header "Host: $HEALTH_HOST" "$HEALTH_URL" >/dev/null 2>&1; then
    curl --fail --silent --show-error --header "Host: $HEALTH_HOST" "$HEALTH_URL"
    echo
    npm run prune:frontend
    echo "Deploy completed successfully."
    exit 0
  fi

  echo "Waiting for Django API ($attempt/$HEALTH_RETRIES)..."
  sleep "$HEALTH_DELAY_SECONDS"
done

echo "ERROR: Django API did not become ready at $HEALTH_URL (Host: $HEALTH_HOST)" >&2
sudo systemctl --no-pager --full status "$SERVICE_NAME" || true
exit 1
