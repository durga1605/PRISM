"""Use a longer signed-cookie session only on the Line Monitoring dashboard."""

from django.conf import settings
from django.contrib.sessions.backends.signed_cookies import SessionStore
from django.contrib.sessions.middleware import SessionMiddleware
from django.core import signing

DASHBOARD_SESSION_AGE = 365 * 24 * 60 * 60
DASHBOARD_SESSION_MARKER = "_line_monitoring_dashboard_session"
SESSION_SALT = "django.contrib.sessions.backends.signed_cookies"
SESSION_EXPIRY_KEY = "_session_expiry"
DASHBOARD_PATH = "/line-monitoring/production-dashboard"


class DashboardSessionStore(SessionStore):
    def __init__(self, session_key=None, *, dashboard_request=False):
        self.dashboard_request = dashboard_request
        super().__init__(session_key)

    def load(self):
        try:
            session_data = signing.loads(
                self.session_key,
                serializer=self.serializer,
                salt=SESSION_SALT,
            )
            max_age = self.get_session_cookie_age()
            if (
                self.dashboard_request
                and session_data.get(DASHBOARD_SESSION_MARKER) is True
                and session_data.get(SESSION_EXPIRY_KEY) == DASHBOARD_SESSION_AGE
            ):
                max_age = DASHBOARD_SESSION_AGE
            return signing.loads(
                self.session_key,
                serializer=self.serializer,
                max_age=max_age,
                salt=SESSION_SALT,
            )
        except Exception:
            self.create()
            return {}


class LineMonitoringSessionMiddleware(SessionMiddleware):
    def process_request(self, request):
        path = (request.path_info or "").rstrip("/")
        dashboard_request = (
            path == DASHBOARD_PATH
            or path.startswith(DASHBOARD_PATH + "/api/")
            or path == DASHBOARD_PATH + "/api"
        )
        request.session = DashboardSessionStore(
            request.COOKIES.get(settings.SESSION_COOKIE_NAME),
            dashboard_request=dashboard_request,
        )

        if not dashboard_request and request.session.get(DASHBOARD_SESSION_MARKER):
            request.session.pop(DASHBOARD_SESSION_MARKER, None)
            request.session.pop(SESSION_EXPIRY_KEY, None)
