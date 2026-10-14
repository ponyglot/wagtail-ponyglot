"""Wagtail admin: the Ponyglot views' URLs and what leads to them: the buttons on pages and
snippets, the *Translations* menu item (the dashboard), and a summary panel on the home page."""

from django.urls import include, path
from django.utils.translation import gettext_lazy as _
from wagtail import hooks
from wagtail.admin.widgets.button import Button  # a menu item in the "⋯" dropdowns

from . import dashboard, views
from .adapter import is_page, snippet_models

LABEL = _("Ponyglot translations")


@hooks.register("register_admin_urls")
def register_admin_urls():
    urls = [
        # Before the per-object URLs: keys always contain ":", these paths never do.
        path("", dashboard.dashboard, name="dashboard"),
        path("run/<slug:action>/", dashboard.dashboard_action, name="dashboard_action"),
        path("<path:key>/translate/", views.translate, name="translate"),
        path("<path:key>/fetch/", views.fetch, name="fetch"),
        path("<path:key>/", views.status, name="status"),
    ]
    return [path("ponyglot/", include((urls, "wagtail_ponyglot"), namespace="wagtail_ponyglot"))]


def _button(obj, user):
    """On the source and on its translations: the view is the unit's."""
    from ponyglot.adapters import registry

    adapter = registry.get("wagtail")
    source = adapter.get_object(adapter.external_key(obj))
    if source is None or not views.can_edit(user, source):
        return
    yield Button(LABEL, views.status_url(source), priority=70, icon_name="globe")


def page_buttons(page, user, view_name=None, next_url=None):
    if is_page(page) and not page.is_root() and not page.alias_of_id:
        yield from _button(page.specific, user)


hooks.register("register_page_header_buttons", page_buttons)
hooks.register("register_page_listing_more_buttons", page_buttons)


@hooks.register("register_snippet_listing_buttons")
def snippet_buttons(snippet, user, next_url=None):
    if type(snippet) in snippet_models():
        yield from _button(snippet, user)


@hooks.register("register_admin_menu_item")
def register_menu_item():
    return dashboard.menu_item()


@hooks.register("register_permissions")
def register_permissions():
    """`ponyglot.use_dashboard` in Wagtail's group editor (*Other permissions*)."""
    from django.contrib.auth.models import Permission

    return Permission.objects.filter(content_type__app_label="ponyglot", codename="use_dashboard")


@hooks.register("construct_homepage_panels")
def add_summary_panel(request, panels):
    if dashboard.allowed(request.user):
        panels.append(dashboard.SummaryPanel())
