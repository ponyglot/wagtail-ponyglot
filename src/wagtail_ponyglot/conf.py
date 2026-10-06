"""Wagtail settings, in `PONYGLOT["WAGTAIL"]`:

PONYGLOT = {
    "API_KEY": …,
    "WAGTAIL": {
        # The (inactive) user that authors translation drafts.
        "USER": "ponyglot",
    },
}
"""

from django.conf import settings


def options():
    return (getattr(settings, "PONYGLOT", {}) or {}).get("WAGTAIL", {}) or {}


def username():
    return options().get("USER", "ponyglot")
