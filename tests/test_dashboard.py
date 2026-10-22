"""The translation dashboard in the Wagtail admin (*Translations*) and its home page panel."""

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from ponyglot import sync
from ponyglot.adapters import registry
from ponyglot.client import Client
from wagtail import hooks

pytestmark = pytest.mark.django_db

URL = "/admin/ponyglot/"


@pytest.fixture
def admin(client, django_user_model):
    client.force_login(django_user_model.objects.create_superuser("admin", "a@example.com", "pw"))
    return client


@pytest.fixture
def editor(client, django_user_model):
    """Can use the Wagtail admin, but not the dashboard."""
    user = django_user_model.objects.create_user("editor", "e@example.com", "pw")
    user.user_permissions.add(Permission.objects.get(codename="access_admin"))
    client.force_login(user)
    return client


@pytest.fixture
def connected(api, cloud, monkeypatch):
    for module in (
        "ponyglot.overview",
        "ponyglot.translations_admin",
        "wagtail_ponyglot.dashboard",
    ):
        monkeypatch.setattr(f"{module}.Client", lambda **kwargs: Client(transport=cloud))
    cache.delete("wagtail_ponyglot:summary")
    return cloud


@pytest.fixture
def synced(article, api, connected):
    sync.backfill()
    sync.run(api)
    return connected


def key(obj):
    return registry.get("wagtail").external_key(obj)


def test_the_menu_item_and_permission(admin, editor, rf, django_user_model):
    request = rf.get("/admin/")
    [item] = [
        fn() for fn in hooks.get_hooks("register_admin_menu_item") if "ponyglot" in fn.__module__
    ]
    request.user = django_user_model.objects.get(username="admin")
    assert item.is_shown(request) and item.url == URL
    request.user = django_user_model.objects.get(username="editor")
    assert not item.is_shown(request)
    assert editor.get(URL)["Location"] == "/admin/"  # Wagtail: permission denied
    [permissions] = [
        fn() for fn in hooks.get_hooks("register_permissions") if "ponyglot" in fn.__module__
    ]
    assert [p.codename for p in permissions] == ["use_dashboard"]


def test_a_group_with_the_permission_may_use_it(editor, django_user_model, synced):
    group = Group.objects.create(name="Translators")
    group.permissions.add(Permission.objects.get(codename="use_dashboard"))
    django_user_model.objects.get(username="editor").groups.add(group)
    assert editor.get(URL).status_code == 200


def test_the_site_per_language_and_the_documents(admin, synced, article):
    synced.states[(key(article), "title", "de")] = "ok"
    page = admin.get(URL).content.decode()
    assert "texts missing or changed" in page and "Translate everything missing" in page
    assert "Fish &amp; Chips" in page  # a document that needs attention
    assert f'href="/admin/ponyglot/{key(article)}/"' in page  # its Ponyglot view
    assert "4 missing" in page  # German: the title is translated
    assert "/admin/ponyglot/suggestion/" not in page  # no Django admin links in Wagtail


def test_filters(admin, synced, article):
    page = admin.get(f"{URL}?language=fr").content.decode()
    assert "<th>French</th>" in page and "<th>German</th>" not in page
    assert ("GET", "/units", None) in synced.requests


def test_translate_everything_and_sync_now(admin, synced):
    response = admin.post(f"{URL}run/translate/", {"languages": ["de", "fr"]})
    assert response["Location"] == URL
    [job] = synced.jobs.values()
    assert (job["type"], job["languages"]) == ("delta", ["de", "fr"])
    assert admin.post(f"{URL}run/fetch/").status_code == 302
    assert sync.last_run() is not None


def test_bulk_translate_selected_documents(admin, synced, article):
    response = admin.post(
        f"{URL}?language=de", {"action": "translate", "keys": [key(article)]}, follow=True
    )
    assert "Translation requested for 1 document" in response.content.decode()
    [job] = synced.jobs.values()
    assert (job["type"], job["units"], job["languages"]) == ("translate", [key(article)], ["de"])


def test_large_translations_ask_first(admin, synced, article):
    synced.confirm_above = 1
    page = admin.post(f"{URL}run/translate/", {"languages": ["de"]}).content.decode()
    assert "needs your confirmation" in page and not synced.jobs
    assert 'action="/admin/ponyglot/run/translate/"' in page
    page = admin.post(URL, {"action": "translate", "keys": [key(article)]}).content.decode()
    assert "needs your confirmation" in page and not synced.jobs
    admin.post(URL, {"action": "translate", "keys": [key(article)], "confirm": "1"})
    assert len(synced.jobs) == 1


def test_without_the_cloud(admin, settings):
    settings.PONYGLOT = {**settings.PONYGLOT, "API_KEY": ""}
    cache.delete("wagtail_ponyglot:summary")
    response = admin.get(URL)
    assert response.status_code == 200 and "help-warning" in response.content.decode()
    assert "be reached right now" in admin.get("/admin/").content.decode()


def test_the_home_page_panel(admin, synced, article):
    page = admin.get("/admin/").content.decode()
    assert "Open the translation dashboard" in page
    assert "missing or changed" in page and "German" in page
    requests = len(synced.requests)
    admin.get("/admin/")
    assert len(synced.requests) == requests  # cached


def test_the_panel_is_only_for_dashboard_users(editor, synced):
    assert "Open the translation dashboard" not in editor.get("/admin/").content.decode()


def test_selected_documents_can_be_published_right_away(admin, synced, article):
    assert "Publish the translation right away" in admin.get(URL).content.decode()
    synced.confirm_above = 1
    page = admin.post(URL, {"action": "translate", "keys": [key(article)], "publish": "1"})
    assert 'name="publish" value="1"' in page.content.decode()
    admin.post(URL, {"action": "translate", "keys": [key(article)], "publish": "1", "confirm": "1"})
    [job] = synced.jobs.values()
    assert job["publish"] is True
