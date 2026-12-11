from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse

from core.models import Profile


class ForcePasswordChangeMiddleware:
    """Send users flagged with Profile.password_changed (set when an admin creates the
    account or resets the password) to the change-password page until they change it."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and not self._is_exempt(request.path):
            if Profile.objects.filter(user=user, password_changed=True).exists():
                return redirect("core:password_change")
        return self.get_response(request)

    @staticmethod
    def _is_exempt(path):
        exempt = (reverse("core:password_change"), reverse("core:log_out"), settings.STATIC_URL)
        return path.startswith(exempt)
