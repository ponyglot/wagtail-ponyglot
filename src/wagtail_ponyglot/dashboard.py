"""The translation dashboard in the Wagtail admin (sidebar: *Translations*), and its summary
panel on the admin's home page.

The same as the Django admin's *Ponyglot › Translation dashboard*, in Wagtail: per language,
what is missing, outdated, in a draft or held by a quality check across the whole site, with
site-wide runs (translate everything missing, sync now), and the documents that need
attention, filtered by content type and language, with a bulk *Translate*. Both use the core's
`ponyglot.overview` and `ponyglot.translations_admin`. Needs `ponyglot.use_dashboard`
(superusers have it; Wagtail's group editor lists it under *Other permissions*).
"""

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from ponyglot import overview, sync
from ponyglot.client import APIError, Client, ConfigurationError
from ponyglot.translations_admin import Scope, dialog_action, dialog_context, overdue
from wagtail.admin.menu import MenuItem
from wagtail.admin.ui.components import Component

PERMISSION = "ponyglot.use_dashboard"
SUMMARY_CACHE_KEY = "wagtail_ponyglot:summary"
SUMMARY_SECONDS = 300  # the home page asks the cloud at most every 5 minutes


def allowed(user):
    return user.has_perm(PERMISSION)


def _scope():
    return Scope(
        title=_("Translations"),
        urls={
            action: reverse("wagtail_ponyglot:dashboard_action", args=[action])
            for action in ("translate", "fetch")
        },
    )


def dashboard(request):
    """The site per language, and the documents that need attention; POST runs a bulk action
    on the selected documents."""
    if not allowed(request.user):
        raise PermissionDenied
    if request.method == "POST":
        response = overview.action(
            request, confirm_template="wagtail_ponyglot/documents_confirm.html"
        )
        return response or redirect(request.get_full_path())
    scope = _scope()
    last_run = sync.last_run()
    context = {
        **overview.context(request),  # the documents
        "site": dialog_context(request, scope),  # the site per language, its jobs
        "title": _("Translations"),
        "last_run": last_run,
        "sync_overdue": overdue(last_run),
    }
    return TemplateResponse(request, "wagtail_ponyglot/dashboard.html", context)


def dashboard_action(request, action):
    """Site-wide runs: translate everything missing or outdated, or sync now."""
    if not allowed(request.user):
        raise PermissionDenied
    if action not in ("translate", "fetch"):
        raise PermissionDenied
    response = dialog_action(
        request, _scope(), action, confirm_template="wagtail_ponyglot/dashboard_confirm.html"
    )
    cache.delete(SUMMARY_CACHE_KEY)
    return response or redirect("wagtail_ponyglot:dashboard")


class DashboardMenuItem(MenuItem):
    def is_shown(self, request):
        return allowed(request.user)


def menu_item():
    return DashboardMenuItem(
        gettext_lazy("Translations"),
        reverse("wagtail_ponyglot:dashboard"),
        icon_name="globe",
        order=850,
    )


# --- The home page panel -----------------------------------------------------------------------


def summary():
    """`(languages, error)`: per target language, the site's counts from the cloud (cached)."""
    cached = cache.get(SUMMARY_CACHE_KEY)
    if cached is not None:
        return cached, ""
    try:
        data = Client(timeout=3, retries=0).site_status()
    except (APIError, ConfigurationError) as error:
        return None, str(error)
    names = dict(settings.LANGUAGES)
    languages = [
        {
            "code": lang["code"],
            "name": names.get(lang["code"], lang["code"].upper()),
            "untranslated": lang.get("missing", 0) + lang.get("stale", 0),
            "review": lang.get("review", 0),
            "held": lang.get("attention", 0),
        }
        for lang in data.get("languages", [])
    ]
    cache.set(SUMMARY_CACHE_KEY, languages, SUMMARY_SECONDS)
    return languages, ""


class SummaryPanel(Component):
    name = "ponyglot_translations"
    order = 150
    template_name = "wagtail_ponyglot/home_panel.html"

    def get_context_data(self, parent_context=None):
        languages, error = summary()
        return {
            "languages": languages or [],
            "error": error,
            "dashboard_url": reverse("wagtail_ponyglot:dashboard"),
            "all_done": languages is not None
            and not any(
                lang["untranslated"] or lang["review"] or lang["held"] for lang in languages
            ),
        }
