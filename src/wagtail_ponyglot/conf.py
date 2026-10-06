"""Wagtail settings, in `PONYGLOT["WAGTAIL"]`:

PONYGLOT = {
    "API_KEY": …,
    "WAGTAIL": {
        # The (inactive) user that authors translation drafts.
        "USER": "ponyglot",
        # Translatable snippet models to sync; default: all (pages are always synced).
        "SNIPPETS": ["home.footer", "blog.category"],
        # Opening the Ponyglot view fetches the object's translations first when they weren't
        # fetched for this long (no sync round ran).
        "FETCH_AFTER_MINUTES": 15,
    },
}
"""

from datetime import timedelta

from django.conf import settings


def options():
    return (getattr(settings, "PONYGLOT", {}) or {}).get("WAGTAIL", {}) or {}


def username():
    return options().get("USER", "ponyglot")


def snippets():
    models = options().get("SNIPPETS")
    return {label.lower() for label in models} if models is not None else None


def fetch_after():
    return timedelta(minutes=options().get("FETCH_AFTER_MINUTES", 15))
