"""Translations into wagtail-localize strings and Wagtail drafts; publishing approves."""

import pytest
from ponyglot import sync
from ponyglot.adapters import registry
from ponyglot.models import Suggestion
from wagtail.models import Page
from wagtail_localize.models import StringTranslation, Translation, TranslationSource

from tests.conftest import publish

pytestmark = pytest.mark.django_db

GERMAN = {
    "title": "Fisch & Pommes",
    "intro": 'Tarife für <a id="a1">Teams</a>',
}


@pytest.fixture
def adapter():
    return registry.get("wagtail")


def translate(cloud, adapter, page, language="de", texts=None, **overrides):
    """Results for every segment of the page (German defaults, `[de] …` for the rest)."""
    for segment in adapter.snapshot(page).segments:
        defaults = GERMAN if language == "de" else {}
        text = {**defaults, **(texts or {})}.get(segment.key, f"[{language}] {segment.text}")
        text = overrides.get(segment.key, text)
        cloud.add_result(
            adapter.external_key(page),
            segment.key,
            language,
            text,
            source=segment.text,
            format=segment.format,
        )


def deliver(api, cloud, adapter, page, **kwargs):
    translate(cloud, adapter, page, **kwargs)
    sync.run(api)


def draft_of(page, locale):
    translated = page.get_translation(locale)
    return translated, translated.get_latest_revision_as_object()


def test_a_new_translation_is_a_draft(adapter, article, api, cloud, locales):
    deliver(api, cloud, adapter, article)
    german, draft = draft_of(article, locales["de"])
    assert not german.live  # nothing published
    assert draft.title == "Fisch & Pommes"
    assert draft.slug == "fisch-pommes"  # follows the translated title
    assert draft.intro == '<p>Tarife für <a href="https://example.com/teams">Teams</a></p>'
    heading, paragraph = draft.body
    assert heading.value == "[de] Usage"
    assert paragraph.value.source == (
        "<p>[de] Shows your energy usage.</p><p>[de] Cancel any time.</p>"
    )
    strings = StringTranslation.objects.filter(locale=locales["de"])
    assert {(s.translation_type, s.tool_name) for s in strings} == {("machine", "Ponyglot")}
    assert Translation.objects.get(target_locale=locales["de"]).enabled
    assert set(Suggestion.objects.values_list("status", flat=True)) == {"drafted"}
    assert len(cloud.acked) == 5


def test_an_update_is_a_new_draft_the_live_page_stays(adapter, article, api, cloud, locales):
    deliver(api, cloud, adapter, article)
    german = publish(article.get_translation(locales["de"]))
    deliver(api, cloud, adapter, article, texts={"title": "Fisch und Pommes"})
    german.refresh_from_db()
    assert german.title == "Fisch & Pommes"  # live
    assert german.get_latest_revision_as_object().title == "Fisch und Pommes"
    assert german.has_unpublished_changes


def test_publishing_approves_with_the_editors_text(
    adapter, article, api, cloud, locales, django_capture_on_commit_callbacks
):
    deliver(api, cloud, adapter, article)
    source = TranslationSource.objects.get_for_instance(article)
    title = StringTranslation.objects.get(
        locale=locales["de"], context__path="title", translation_of__segments__source=source
    )
    title.data = "Fisch &amp; Chips"
    title.translation_type = "manual"
    title.save()
    with django_capture_on_commit_callbacks(execute=True):  # Wagtail publishes on commit
        Translation.objects.get(target_locale=locales["de"]).save_target(publish=True)
    statuses = dict(Suggestion.objects.values_list("field", "status"))
    assert set(statuses.values()) == {"applied"}
    assert Suggestion.objects.get(field="title").final_text == "Fisch & Chips"
    sync.run(api)
    reviews = {review["id"]: review for review in cloud.reviews}
    title_review = reviews[Suggestion.objects.get(field="title").result_id]
    assert title_review == {
        "id": title_review["id"],
        "outcome": "approved",
        "text": "Fisch & Chips",
    }


def test_an_editors_own_translation_is_kept(adapter, article, api, cloud, locales):
    deliver(api, cloud, adapter, article)
    title = StringTranslation.objects.get(locale=locales["de"], context__path="title")
    title.data = "Mein Titel"
    title.translation_type = "manual"
    title.save()
    deliver(api, cloud, adapter, article, texts={"title": "Fisch und Pommes"})
    title.refresh_from_db()
    assert title.data == "Mein Titel"
    pending = Suggestion.objects.get(field="title", status="pending")
    assert pending.text == "Fisch und Pommes"  # waits for an editor


def test_no_page_without_a_translated_parent(adapter, article, api, cloud, locales):
    deliver(api, cloud, adapter, article, language="fr")
    assert article.get_translation_or_none(locales["fr"]) is None
    assert not Page.objects.filter(locale=locales["fr"]).exists()  # no parents copied
    assert set(Suggestion.objects.values_list("status", flat=True)) == {"pending"}


def test_waiting_pages_follow_once_their_parent_is_translated(
    adapter, article, home, api, cloud, locales
):
    deliver(api, cloud, adapter, article, language="fr")  # waits: no French home yet
    deliver(api, cloud, adapter, home, language="fr")  # creates it (and retries the article)
    french = article.get_translation(locales["fr"])
    assert french.get_parent().specific.get_translation(locales["en"]).pk == home.pk
    assert french.get_latest_revision_as_object().title == "[fr] Fish & Chips"
    assert set(Suggestion.objects.values_list("status", flat=True)) == {"drafted"}


def test_parents_are_written_first_in_one_delivery(adapter, article, home, api, cloud, locales):
    translate(cloud, adapter, article, language="fr")
    translate(cloud, adapter, home, language="fr")
    sync.run(api)
    assert article.get_translation_or_none(locales["fr"]) is not None


def test_a_page_translated_by_hand_is_not_written(adapter, article, api, cloud, locales):
    german = article.copy_for_translation(locales["de"])  # no wagtail-localize sync
    deliver(api, cloud, adapter, article)
    german.refresh_from_db()
    assert german.title == "Fish & Chips"
    assert german.get_latest_revision() is None or (
        german.get_latest_revision_as_object().title == "Fish & Chips"
    )
    assert set(Suggestion.objects.values_list("status", flat=True)) == {"pending"}


def test_an_alias_becomes_a_draft_and_stays_live_as_it_was(adapter, article, api, cloud, locales):
    german_home = article.get_parent().get_translation(locales["de"])
    # As wagtail-localize's synchronised trees create them: same translation key.
    alias = article.create_alias(
        parent=german_home, update_locale=locales["de"], reset_translation_key=False
    )
    deliver(api, cloud, adapter, article)
    alias.refresh_from_db()
    assert alias.alias_of_id is None and alias.live
    assert alias.specific.title == "Fish & Chips"  # live: the content the alias showed
    assert alias.get_latest_revision_as_object().title == "Fisch & Pommes"


def test_a_changed_source_makes_results_outdated(adapter, article, api, cloud, locales):
    translate(cloud, adapter, article)
    article.title = "Fish and chips"
    article.save_revision().publish()
    sync.run(api)
    assert Suggestion.objects.get(field="title").status == "outdated"
    _german, draft = draft_of(article, locales["de"])
    assert draft.title == "Fish and chips"  # the source until it's translated again


def test_deleting_the_translated_page_rejects_its_draft(adapter, article, api, cloud, locales):
    deliver(api, cloud, adapter, article)
    article.get_translation(locales["de"]).delete()
    assert set(Suggestion.objects.values_list("status", flat=True)) == {"rejected"}


def test_deleting_the_source_page_deletes_the_unit(adapter, article, api, cloud):
    sync.backfill()
    sync.run(api)
    key = adapter.external_key(article)
    article.delete()
    sync.run(api)
    assert key in cloud.deleted


def test_apply_writes_over_an_editors_string(adapter, article, api, cloud, locales):
    from ponyglot.suggestions import apply

    deliver(api, cloud, adapter, article)
    title = StringTranslation.objects.get(locale=locales["de"], context__path="title")
    title.data = "Mein Titel"
    title.translation_type = "manual"
    title.save()
    deliver(api, cloud, adapter, article, texts={"title": "Fisch und Pommes"})
    assert apply(Suggestion.objects.filter(status="pending")).applied == 1
    title.refresh_from_db()
    assert title.data == "Fisch und Pommes"
    assert Suggestion.objects.get(field="title", text="Fisch und Pommes").status == "drafted"
