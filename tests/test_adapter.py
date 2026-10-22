"""Pages as units: wagtail-localize's strings as segments."""

import pytest
from ponyglot import sync
from ponyglot.adapters import registry
from ponyglot.models import SyncState
from wagtail_localize.models import StringTranslation, TranslationSource

pytestmark = pytest.mark.django_db


@pytest.fixture
def adapter():
    return registry.get("wagtail")


def test_snapshot_segments(adapter, article):
    unit = adapter.snapshot(article)
    assert unit.external_key == f"wagtail:page:{article.translation_key}"
    by_key = {segment.key: segment for segment in unit.segments}
    heading, paragraph = (block.id for block in article.body)
    assert list(by_key) == [
        "title",
        "intro",
        f"body.{heading}",
        f"body.{paragraph}",
        f"body.{paragraph}#2",
    ]  # no slug: it follows the translated title
    title = by_key["title"]
    assert (title.text, title.format, title.kind, title.max_length) == (
        "Fish & Chips",  # entities decoded for plain text
        "plain",
        "title",
        255,
    )
    assert (by_key["intro"].text, by_key["intro"].format) == (
        'Plans for <a id="a1">teams</a>',  # the link's href stays out of the text
        "html",
    )
    assert by_key[f"body.{paragraph}#2"].text == "Cancel any time."
    assert [segment.position for segment in unit.segments] == sorted(
        segment.position for segment in unit.segments
    )
    assert unit.writable_languages == ["de", "fr"]
    assert unit.path == "/fish-chips/"


def test_only_live_source_pages(adapter, article, home, locales):
    draft = home.add_child(instance=type(article)(title="Draft", slug="draft", live=False))
    keys = [adapter.external_key(page) for page in adapter.iter_objects()]
    assert adapter.external_key(article) in keys
    assert adapter.external_key(draft) not in keys
    german_home = home.get_translation(locales["de"])
    assert adapter.external_key(german_home) == adapter.external_key(home)  # one unit
    assert adapter.get_object(adapter.external_key(german_home)).pk == home.pk
    assert adapter.snapshot(draft) is None


def test_backfill_pushes_pages(adapter, article, api, cloud):
    sync.backfill()
    sync.run(api)
    pushed = cloud.units[adapter.external_key(article)]
    assert pushed["adapter"] == "wagtail" and pushed["label"] == "Fish & Chips"


def test_existing_translations_are_imported_on_the_first_push(adapter, article, locales):
    german = article.copy_for_translation(locales["de"])
    german.save_revision().publish()
    source, _ = TranslationSource.get_or_create_from_instance(article)
    segment = source.stringsegment_set.get(context__path="title")
    StringTranslation.objects.create(
        translation_of=segment.string,
        locale=locales["de"],
        context=segment.context,
        data="Fisch &amp; Pommes",
        translation_type="manual",
    )
    title = next(s for s in adapter.snapshot(article).segments if s.key == "title")
    assert title.translations == {"de": "Fisch & Pommes"}


def test_publishing_the_source_marks_it_dirty(article):
    SyncState.objects.all().delete()
    article.title = "Fish and chips"
    article.save_revision().publish()
    assert SyncState.objects.get().external_key == f"wagtail:page:{article.translation_key}"


def test_prune_finds_pages_from_another_database(adapter, article, api, cloud):
    """Seeding a second database gives the same page another translation key: the cloud's unit
    of the first one has no page here."""
    sync.backfill()
    sync.run(api)
    gone = "wagtail:page:1134fa17-8f41-472b-bd25-a5d61ef89b5c"
    cloud.units[gone] = {"external_key": gone, "label": article.title, "segments": []}
    assert [key for key, _ in sync.prune(api).orphans] == [gone]
    sync.prune(api, delete=True)
    assert cloud.deleted == [gone] and adapter.external_key(article) in cloud.units
