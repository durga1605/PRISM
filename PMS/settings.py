"""Django settings for PMS project."""

import os
import sys
from pathlib import Path

from celery.schedules import crontab
from cryptography.fernet import Fernet
from decouple import config
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = config("SECRET_KEY")
ALLOWED_HOSTS = ["*"]

DEBUG = False
if len(sys.argv) > 1 and sys.argv[1] == "runserver":
    DEBUG = True

INSTALLED_APPS = [
    "csp",
    "core",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "csp.middleware.CSPMiddleware",  # ✅ ADDED CSP MIDDLEWARE
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "base-uri": ["'self'"],
        "connect-src": ["'self'"],
        "default-src": ["'self'"],
        "font-src": ["'self'", "data:"],
        "frame-src": ["'self'"],
        "img-src": ["'self'", "data:"],
        "object-src": ["'none'"],
        "script-src": ["'self'"],
        # Hope UI / Bootstrap set element styles at runtime; icon fonts use data: URIs
        "style-src": ["'self'", "'unsafe-inline'"],
    }
}

PRINTER_IP = config("PRINTER_IP")
ROOT_URLCONF = "PMS.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.employee_name",
                "core.context_processors.user_role",
                "core.context_processors.plant_code",
                "core.context_processors.show_sidebar",
                "core.context_processors.nav_modules",
            ],
        },
    },
]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.dummy",  # special dummy backend — no real DB
    }
}

SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
WSGI_APPLICATION = "PMS.wsgi.application"
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

MONGO_USERNAME = config("USER_NAME")
PASSWORD_ENCRYPTED = config("PASSWORD")
MONGO_AUTH_DB = config("AUTH_DB")
MONGO_HOST = config("HOST")
BAPI_API = config("BAPI_API")
MAIL_API_URL = config("MAIL_API_URL")
MAIL_API_TOKEN = config("MAIL_API_TOKEN")
LOGIN_REDIRECT_URL = "/"
LOGIN_URL = "/"

fernet = Fernet(SECRET_KEY.encode())
MONGO_PASSWORD = fernet.decrypt(PASSWORD_ENCRYPTED.encode()).decode()

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static_files/"
STATIC_ROOT = BASE_DIR / "static_files"
STATICFILES_DIRS = [BASE_DIR / "core" / "static"]
MEDIA_URL = "/media/"
MEDIA_ROOT = f"{BASE_DIR}/media/"
APILOGIN = config("APILOGIN")
BAPI_API = config("BAPI_API")
SESSION_COOKIE_NAME = "sessionid_app1"
SESSION_COOKIE_AGE = 10800  # 1 hour in seconds

DATA_UPLOAD_MAX_NUMBER_FIELDS = 50000

PLANT_CODES = ["002", "034", "041", "143"]
CELERY_BROKER_URL = "redis://localhost:6379/0"
CELERY_RESULT_BACKEND = "redis://localhost:6379/0"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "Asia/Kolkata"
CELERY_ENABLE_UTC = False

MTLINK_API_BASE_URL = config("MTLINK_API_BASE_URL")
MTLINK_API_USERNAME = config("MTLINK_API_USERNAME")
MTLINK_API_PASSWORD = config("MTLINK_API_PASSWORD")
MTLINK_API_TIMEOUT = int(config("MTLINK_API_TIMEOUT", 10))
if MTLINK_API_TIMEOUT < 5:
    MTLINK_API_TIMEOUT = 10

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": "redis://127.0.0.1:6379/1",
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
        },
    }
}

CELERY_BEAT_SCHEDULE = {
    # Shift 1: 8:00 AM to 4:30 PM (save at 4:30 PM)
    "save-shiftwise-oee-shift1": {
        "task": "shiftwiseoee",
        "schedule": crontab(hour=16, minute=25),
        "kwargs": {"shift": "Shift 1"},
    },
    # Shift 2: 16:30–01:00 IST — save 5 minutes before shift ends (00:55)
    "save-shiftwise-oee-shift2": {
        "task": "shiftwiseoee",
        "schedule": crontab(hour=0, minute=55),
        "kwargs": {"shift": "Shift 2"},
    },
    # Shift 3: 1:00 AM to 8:00 AM (save at 8:00 AM)
    "save-shiftwise-oee-shift3": {
        "task": "shiftwiseoee",
        "schedule": crontab(hour=7, minute=55),  # 8:00 AM
        "kwargs": {"shift": "Shift 3"},
    },
    # WIP Dashboard: Save daily at 7:57 AM (data from 8 AM previous day to 8 AM today)
    "save-wip-daily": {
        "task": "core.tasks.save_wip_daily",
        "schedule": crontab(hour=7, minute=57),
    },
    "save-daywise-oee": {
        "task": "core.tasks.save_daywise_oee",
        "schedule": crontab(hour=7, minute=55),
    },
    # "save-data-every-5-sec": {
    #     "task": "core.tasks.save_data_task",  # ✅ FIXED PATH
    #     "schedule": 5.0,
    # },
    # Tool calibration mails (migrated from django-crontab)
    "send-tool-calibration-due-soon": {
        "task": "core.tasks.run_tool_calibration_due_soon_mail",
        "schedule": crontab(hour=6, minute=0),
    },
    "send-tool-calibration-overdue": {
        "task": "core.tasks.run_tool_calibration_overdue_mail",
        "schedule": crontab(hour=6, minute=0),
    },
    "send-tool-calibration-completed": {
        "task": "core.tasks.run_tool_calibration_completed_mail",
        "schedule": crontab(hour=6, minute=0, day_of_week="1"),
    },
}
