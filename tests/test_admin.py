"""The Ponyglot view in the Wagtail admin, its buttons, and the "Machine translate" backend."""

import pytest
from ponyglot import sync
from ponyglot.adapters import registry
from ponyglot.client import Client
from ponyglot.fingerprint import fingerprint
from ponyglot.models import Suggestion
from wagtail import hooks
from wagtail.models import Locale
from wagtail_localize.models import StringTranslation, Translation, TranslationSource
from wagtail_localize.strings import StringValue

from wagtail_ponyglot.machine_translator import PonyglotMachineTranslator

pytestmark = pytest.mark.django_db


@pytest.fixture
def adapter():
    return registry.get("wagtail")


@pytest.fixture
def admin(client, django_user_model):
    user = django_user_model.objects.create_superuser("admin", "admin@example.com", "pw")
    client.force_login(user)
    client.user = user
    return client


@pytest.fixture
def connected(api, cloud, monkeypatch):
    monkeypatch.setattr("wagtail_ponyglot.views._client", lambda: Client(transport=cloud))
    return cloud


def url(adapter, obj, action=""):
    return f"/admin/ponyglot/{adapter.external_key(obj)}/{action + '/' if action else ''}"


def test_the_status_view(adapter, article, admin, connected, api):
    sync.backfill()
    sync.run(api)
    connected.states[(adapter.external_key(article), "title", "de")] = "ok"
    page = admin.get(url(adapter, article)).content.decode()
    assert "Translations of “Fish &amp; Chips”" in page
    assert "4 texts missing or changed" in page  # German: the title is translated
    assert "5 texts missing or changed" in page  # French
    assert "Translate what" in page and "missing or changed</button>" in page


def test_translate_and_fetch(adapter, article, admin, connected, locales):
    key = adapter.external_key(article)
    response = admin.post(url(adapter, article, "translate"), {"languages": ["de"]})
    assert response.status_code == 302
    [job] = connected.jobs.values()
    assert (job["units"], job["languages"]) == ([key], ["de"])
    assert key in connected.units  # sent first
    for segment in connected.units[key]["segments"]:
        connected.add_result(
            key,
            segment["key"],
            "de",
            f"[de] {segment['text']}",
            source=segment["text"],
            format=segment.get("format", "plain"),
        )
    admin.post(url(adapter, article, "fetch"))
    german = article.get_translation(locales["de"])
    assert german.get_latest_revision_as_object().title == "[de] Fish & Chips"
    page = admin.get(url(adapter, article)).content.decode()
    assert "5 translations in a draft" in page and "Review and publish" in page


def test_large_translations_ask_first(adapter, article, admin, connected):
    connected.confirm_above = 1
    page = admin.post(url(adapter, article, "translate")).content.decode()
    assert "needs your confirmation" in page and not connected.jobs
    admin.post(url(adapter, article, "translate"), {"confirm": "1"})
    assert len(connected.jobs) == 1


def test_editors_need_edit_permission(adapter, article, client, django_user_model, connected):
    from django.contrib.auth.models import Permission

    user = django_user_model.objects.create_user("viewer", password="pw")
    user.user_permissions.add(Permission.objects.get(codename="access_admin"))
    client.force_login(user)
    # Wagtail answers a missing permission with a redirect to the dashboard.
    response = client.get(url(adapter, article))
    assert (response.status_code, response["Location"]) == (302, "/admin/")
    assert client.get("/admin/ponyglot/wagtail:page:nothing/").status_code == 404


def test_buttons(adapter, article, admin, locales):
    buttons = [
        button
        for hook in hooks.get_hooks("register_page_header_buttons")
        for button in hook(article, admin.user, "edit")
    ]
    [ours] = [button for button in buttons if button.url == url(adapter, article)]
    # A menu item (Wagtail 7.0's Button has no `allow_in_dropdown`: always in the menu).
    assert getattr(ours, "allow_in_dropdown", True) and "button-secondary" not in ours.classname
    german = article.copy_for_translation(locales["de"])
    buttons = [
        button.url
        for hook in hooks.get_hooks("register_page_header_buttons")
        for button in hook(german, admin.user, "edit")
    ]
    assert url(adapter, article) in buttons  # on translations too: the same unit


def test_machine_translate_answers_from_delivered_translations(
    adapter, article, api, cloud, locales
):
    key = adapter.external_key(article)
    title = next(s for s in adapter.snapshot(article).segments if s.key == "title")
    cloud.add_result(key, "title", "de", "Fisch & Pommes", source=title.text)
    sync.run(api)
    translator = PonyglotMachineTranslator({})
    english, german = locales["en"], locales["de"]
    assert translator.can_translate(english, german)
    assert not translator.can_translate(german, english)
    fish, other = StringValue("Fish &amp; Chips"), StringValue("Unknown")
    assert translator.translate(english, german, [fish, other]) == {
        fish: StringValue("Fisch &amp; Pommes")
    }
    Suggestion.objects.update(status="rejected")
    assert translator.translate(english, german, [fish]) == {}


def test_machine_translate_in_wagtail_localize(article, locales, django_user_model):
    from wagtail_localize.views.edit_translation import apply_machine_translation

    Suggestion.objects.create(
        result_id="r_1",
        adapter="wagtail",
        external_key="wagtail:page:x",
        field="title",
        language="de",
        text="Fisch & Pommes",
        source_fingerprint=fingerprint("Fish & Chips"),
        status="applied",
    )
    source, _ = TranslationSource.get_or_create_from_instance(article)
    translation = Translation.objects.create(source=source, target_locale=locales["de"])
    translation.save_target(publish=False)  # "Translate this page": the German draft
    editor = django_user_model.objects.create_superuser("editor", "editor@example.com", "pw")
    assert apply_machine_translation(translation.pk, editor, PonyglotMachineTranslator({}))
    filled = StringTranslation.objects.filter(locale=Locale.objects.get(language_code="de"))
    assert [(s.data, s.tool_name) for s in filled] == [("Fisch &amp; Pommes", "Ponyglot")]
