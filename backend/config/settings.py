"""Django settings for the FT Workspace API."""

import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    return default if value is None else value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "django-insecure-local-development-only")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
# Địa chỉ tạm khi DNS fermat.vn hỏng (sslip.io trỏ thẳng vào IP VPS).
TEMP_SSLIP_HOST = "workspace.103.142.27.69.sslip.io"
if TEMP_SSLIP_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(TEMP_SSLIP_HOST)

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "corsheaders", "rest_framework", "rest_framework.authtoken",
    "authentication", "social", "examination", "email_builder", "digital_training", "attendance", "work_schedule",
    "documents", "company_accounts", "mcp_oauth", "chatbot", "news_posts",
    "publishing",
    "site_articles",
    "gmail_assistant", "zalo_bot",
    "office",
    "khaothi_report",
    "video_studio",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [], "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.debug", "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages",
    ]},
}]

# Local development keeps the database in backend/db.sqlite3. On the production
# host, even an ad-hoc `manage.py` command must use the durable data directory;
# otherwise it silently opens a second, empty SQLite file inside a Git release.
_default_database_path = BASE_DIR / "db.sqlite3"
_configured_database_path = os.getenv("DJANGO_DB_PATH", "").strip()
_workspace_data_dir = Path(os.getenv("WORKSPACE_DATA_DIR", "/home/workspace/ft-workspace-data")).expanduser()
_is_workspace_production = os.name != "nt" and str(PROJECT_ROOT).startswith("/var/www/ft-workspace")
if _configured_database_path:
    DATABASE_PATH = Path(_configured_database_path).expanduser()
elif _is_workspace_production:
    DATABASE_PATH = _workspace_data_dir / "workspace.sqlite3"
else:
    DATABASE_PATH = _default_database_path
if not DATABASE_PATH.is_absolute():
    DATABASE_PATH = (PROJECT_ROOT / DATABASE_PATH).resolve()

DATABASES = {"default": {"ENGINE": "config.sqlite", "NAME": DATABASE_PATH, "OPTIONS": {"timeout": 30}}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "vi"
TIME_ZONE = "Asia/Ho_Chi_Minh"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Django 5.1 bỏ STATICFILES_STORAGE; dùng STORAGES (có từ 4.2).
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
MEDIA_URL = "/uploads/"
MEDIA_ROOT = PROJECT_ROOT / "uploads"
# Thư mục lưu video dựng bởi video_studio (MP4). Trên VPS dùng thư mục dữ liệu
# bền vững, không nằm trong bản phát hành Git; mọi đường dẫn ra ngoài thư mục này
# đều bị API chặn.
_video_output_env = os.getenv("VIDEO_STUDIO_OUTPUT_DIR", "").strip()
if _video_output_env:
    VIDEO_STUDIO_OUTPUT_DIR = str(Path(_video_output_env).expanduser())
elif _is_workspace_production:
    VIDEO_STUDIO_OUTPUT_DIR = str(_workspace_data_dir / "video-studio")
else:
    VIDEO_STUDIO_OUTPUT_DIR = str(PROJECT_ROOT / "uploads" / "video-studio")

# Google Sheet exports read by the school-list import, shared by every server
# process for the 30 minutes an operator spends checking the schools.
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    # Giới hạn tra cứu công khai: dùng chung giữa các worker gunicorn.
    "lookup_throttle": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.getenv("LOOKUP_THROTTLE_CACHE_DIR", os.path.join(tempfile.gettempdir(), "ft-lookup-throttle")),
        "TIMEOUT": 10 * 60,
        "OPTIONS": {"MAX_ENTRIES": 20000},
    },
    "school_sheet": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.getenv("SCHOOL_SHEET_CACHE_DIR", os.path.join(tempfile.gettempdir(), "ft-school-sheet-cache")),
        "TIMEOUT": 30 * 60,
        "OPTIONS": {"MAX_ENTRIES": 200},
    },
}
# Keep under nginx's 12 MB request cap. Email-builder uploads are optimised in
# the browser first; this remains a server-side guard for every caller.
# Accountants who sign step 3 of a funding proposal and may archive it to Drive.
FUNDING_ACCOUNTANT_EMAILS = [email.lower() for email in env_list("FUNDING_ACCOUNTANT_EMAILS", "hanh@fermat.edu.vn")]
# Staff who may sign the department-head box of their OWN proposal with the manager's saved
# signature while the manager is away (the accountant still checks and signs last).
FUNDING_ACCOUNTANT_PROXY_EMAILS = [email.lower() for email in env_list("FUNDING_ACCOUNTANT_PROXY_EMAILS", "sondc@fermat.edu.vn")]
FUNDING_PROXY_SIGNER_EMAILS = [email.lower() for email in env_list("FUNDING_PROXY_SIGNER_EMAILS", "phuongnt@fermat.edu.vn")]
# Leaders any employee may pick as the approver (manager box) of a funding proposal.
FUNDING_APPROVER_EMAILS = [email.lower() for email in env_list("FUNDING_APPROVER_EMAILS", "liennt@fermat.edu.vn,dungpv@fermat.edu.vn")]
MAX_UPLOAD_SIZE = int(os.getenv("MAX_UPLOAD_SIZE_BYTES", str(10 * 1024 * 1024)))
# Work-schedule rows are currently treated as unconfirmed training suggestions.
# Keep direct/customer-created Digital Training sessions authoritative while the
# reconciliation workflow is being introduced.
WORK_SCHEDULE_TRAINING_PROJECTION_ENABLED = False
# The mirror image of the setting above. Đào tạo số sessions used to copy
# themselves onto the instructor's personal schedule, so Lịch cá nhân filled up
# with identically shaped rows their owner never wrote. The two calendars are
# separate: a training session belongs to Đào tạo số, and staff add their own
# work-schedule row when they want one.
TRAINING_WORK_SCHEDULE_PROJECTION_ENABLED = False
# Friday reporting destinations. These defaults are the Fermat shared
# workbooks; deployments may point to an alternate test or production copy.
WEEKLY_REPORT_SHEET_ID = os.getenv(
    "WEEKLY_REPORT_SHEET_ID", "1yF78pcry1Pls6M-8f373eVLnsSCVX_QOvvfpD5SYYkM"
).strip()
WEEKLY_REPORT_DOCUMENT_ID = os.getenv(
    "WEEKLY_REPORT_DOCUMENT_ID", "1TxSOV4atjOgNcRbW6h3Z_KFBoO7Rr8R3vbIzaXiOij8"
).strip()
# Required only for the external AI callback endpoint. Keep it different from
# the Sheet webhook secret so an AI integration can refresh reports but cannot
# submit work-schedule edits.
WEEKLY_REPORT_WEBHOOK_SECRET = os.getenv("WEEKLY_REPORT_WEBHOOK_SECRET", "")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000", "http://127.0.0.1:3000",
    "http://localhost:5173", "http://127.0.0.1:5173",
    "https://chatgpt.com", "https://chat.openai.com", "https://claude.ai",
]
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https://.*\.openai\.com$",
    r"^https://.*\.chatgpt\.com$",
    r"^https://.*\.claude\.ai$",
]
CORS_ALLOW_CREDENTIALS = True
USE_X_FORWARDED_HOST = True
CSRF_TRUSTED_ORIGINS = env_list(
    "CSRF_TRUSTED_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
)
if f"https://{TEMP_SSLIP_HOST}" not in CSRF_TRUSTED_ORIGINS:
    CSRF_TRUSTED_ORIGINS.append(f"https://{TEMP_SSLIP_HOST}")

REST_FRAMEWORK = {
    "EXCEPTION_HANDLER": "config.api_errors.exception_handler",
    "DEFAULT_AUTHENTICATION_CLASSES": ["authentication.auth.DjangoTokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["authentication.permissions.IsAuthenticated"],
}

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Outgoing mail (Coi thi: invitations to invigilators). Unset EMAIL_HOST keeps
# sending off; the screens then offer a pre-filled Gmail draft instead.
EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587") or 587)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "1").strip() not in ("0", "false", "False")
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "").strip() or (f"FermatTech Khảo thí <{EMAIL_HOST_USER}>" if EMAIL_HOST_USER else "webmaster@localhost")
SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("CSRF_COOKIE_SECURE", not DEBUG)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# Zalo Bot Platform Configuration
ZALO_BOT_TOKEN = os.getenv("ZALO_BOT_TOKEN", "").strip()
ZALO_BOT_WEBHOOK_SECRET = os.getenv("ZALO_BOT_WEBHOOK_SECRET", "").strip()
ZALO_BOT_API_BASE = os.getenv("ZALO_BOT_API_BASE", "https://bot-api.zaloplatforms.com").strip()
ZALO_BOT_MONTHLY_CAP = int(os.getenv("ZALO_BOT_MONTHLY_CAP", "2500") or 2500)
ZALO_BOT_MOCK_MODE = env_bool("ZALO_BOT_MOCK_MODE", False)

