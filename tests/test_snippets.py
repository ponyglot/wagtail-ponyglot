"""Translatable snippets: with draft states like pages; without them, strings only."""

import pytest
from ponyglot import sync
from ponyglot.adapters import registry
from ponyglot.models import Suggestion, SyncState
from wagtail_localize.models import StringTranslation, Translation, TranslationSource

from tests.testapp.models import Category, Footer

pytestmark = pytest.mark.django_db


@pytest.fixture
def adapter():
    return registry.get("wagtail")


@pytest.fixture
def footer(locales):
    footer = Footer.objects.create(text="Made with care", locale=locales["en"], live=False)
    footer.save_revision().publish()
    footer.refresh_from_db()
    return footer


@pytest.fixture
def category(locales):
    return Category.objects.create(name="Energy", locale=locales["en"])


def deliver(api, cloud, adapter, obj, language="de", text=None):
    for segment in adapter.snapshot(obj).segments:
        cloud.add_result(
            adapter.external_key(obj),
            segment.key,
            language,
            text or f"[{language}] {segment.text}",
            source=segment.text,
            format=segment.format,
        )
    sync.run(api)


def test_snippets_are_units(adapter, footer, category, home):
    keys = {adapter.external_key(obj) for obj in adapter.iter_objects()}
    assert f"wagtail:snippet:testapp.footer:{footer.translation_key}" in keys
    assert f"wagtail:snippet:testapp.category:{category.translation_key}" in keys
    unit = adapter.snapshot(category)
    assert [(s.key, s.text) for s in unit.segments] == [("name", "Energy")]
    assert adapter.get_object(unit.external_key) == category
    assert ("wagtail:snippet:testapp.category:", "categories") in adapter.content_kinds()


def test_only_configured_snippets(adapter, footer, category, settings):
    settings.PONYGLOT = {**settings.PONYGLOT, "WAGTAIL": {"SNIPPETS": ["testapp.footer"]}}
    keys = {adapter.external_key(obj) for obj in adapter.iter_objects()}
    assert adapter.external_key(footer) in keys and adapter.external_key(category) not in keys
    assert adapter.get_object(adapter.external_key(category)) is None


def test_a_snippet_with_drafts_gets_a_draft(adapter, footer, api, cloud, locales):
    deliver(api, cloud, adapter, footer)
    german = footer.get_translation(locales["de"])
    assert not german.live
    assert german.get_latest_revision_as_object().text == "[de] Made with care"
    assert Suggestion.objects.get().status == "drafted"


def test_publishing_a_snippet_translation_approves(
    adapter, footer, api, cloud, locales, django_capture_on_commit_callbacks
):
    deliver(api, cloud, adapter, footer)
    with django_capture_on_commit_callbacks(execute=True):
        Translation.objects.get(target_locale=locales["de"]).save_target(publish=True)
    assert Suggestion.objects.get().status == "applied"


def test_publishing_the_source_snippet_marks_it_dirty(footer):
    SyncState.objects.all().delete()
    footer.text = "Made with love"
    footer.save_revision().publish()
    assert SyncState.objects.get().external_key.startswith("wagtail:snippet:testapp.footer:")


def test_a_snippet_without_drafts_isnt_created(adapter, category, api, cloud, locales):
    deliver(api, cloud, adapter, category)
    assert category.get_translation_or_none(locales["de"]) is None  # creating it publishes
    assert Suggestion.objects.get().status == "pending"


def test_a_synced_snippet_without_drafts_gets_strings_saving_approves(
    adapter, category, api, cloud, locales
):
    source, _ = TranslationSource.get_or_create_from_instance(category)
    translation = Translation.objects.create(source=source, target_locale=locales["de"])
    translation.save_target()  # wagtail-localize's "Translate": the source text, live
    german = category.get_translation(locales["de"])
    deliver(api, cloud, adapter, category)
    german.refresh_from_db()
    assert german.name == "Energy"  # not saved: that would publish
    assert StringTranslation.objects.get(locale=locales["de"]).data == "[de] Energy"
    assert Suggestion.objects.get().status == "drafted"
    translation.save_target()  # the editor saves it in wagtail-localize's editor
    german.refresh_from_db()
    assert german.name == "[de] Energy"
    assert Suggestion.objects.get().status == "applied"


def test_waiting_snippet_strings_follow_once_it_is_translated(
    adapter, category, footer, api, cloud, locales
):
    deliver(api, cloud, adapter, category)  # waits: no German category yet
    source, _ = TranslationSource.get_or_create_from_instance(category)
    Translation.objects.create(source=source, target_locale=locales["de"]).save_target()
    deliver(api, cloud, adapter, footer)  # any later delivery retries what waits
    assert (
        StringTranslation.objects.get(locale=locales["de"], translation_of__data="Energy").data
        == "[de] Energy"
    )
    assert Suggestion.objects.get(external_key=adapter.external_key(category)).status == ("drafted")


def test_deleting_snippets(adapter, category, footer, api, cloud, locales):
    sync.backfill()
    sync.run(api)
    key = adapter.external_key(category)
    category.delete()
    sync.run(api)
    assert key in cloud.deleted
    deliver(api, cloud, adapter, footer)
    footer.get_translation(locales["de"]).delete()
    assert Suggestion.objects.get().status == "rejected"
