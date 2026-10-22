"""Publishing right away on the requesting editor's behalf (cloud ADR 0022)."""

import pytest
from django.contrib.auth.models import Group, Permission
from ponyglot import sync
from ponyglot.adapters import registry
from ponyglot.models import Suggestion
from wagtail.models import GroupPagePermission, Page, PageLogEntry

pytestmark = pytest.mark.django_db

adapter = registry.get("wagtail")


@pytest.fixture
def admin(django_user_model):
    return django_user_model.objects.create_superuser("admin", "a@example.com", "pw")


def translate(cloud, page, user, language="de"):
    for segment in adapter.snapshot(page).segments:
        cloud.add_result(
            adapter.external_key(page),
            segment.key,
            language,
            f"[{language}] {segment.text}",
            source=segment.text,
            format=segment.format,
            publish_as=user.pk,
        )


def test_published_as_the_editor(article, api, cloud, locales, admin):
    translate(cloud, article, admin)
    report = sync.run(api)

    german = article.get_translation(locales["de"])
    assert german.live and german.title == "[de] Fish & Chips"
    # The draft's author is the connector; the publication is the editor's (Wagtail's log).
    log = PageLogEntry.objects.filter(page=german, action="wagtail.publish").get()
    assert log.user == admin
    assert set(Suggestion.objects.values_list("status", "decided_by")) == {("published", admin.pk)}
    assert not report.warnings
    sync.run(api)
    assert {(r["outcome"], r["reviewer"]) for r in cloud.reviews} == {("published", "admin")}


def test_without_a_translated_parent_nothing_is_written_or_published(
    article, api, cloud, locales, admin
):
    translate(cloud, article, admin, language="fr")  # the French home page doesn't exist
    report = sync.run(api)
    assert article.get_translation_or_none(locales["fr"]) is None
    assert "not written" in report.warnings[0]


def test_an_editor_who_may_not_publish(article, api, cloud, locales, django_user_model):
    editor = django_user_model.objects.create_user("editor", password="pw")
    editor.user_permissions.add(Permission.objects.get(codename="access_admin"))
    group = Group.objects.create(name="Writers")
    for permission in ("add_page", "change_page"):  # no publish_page
        GroupPagePermission.objects.create(
            group=group,
            page=Page.objects.get(depth=1),
            permission=Permission.objects.get(codename=permission),
        )
    editor.groups.add(group)
    translate(cloud, article, editor)
    report = sync.run(api)
    german = article.get_translation(locales["de"])
    assert not german.live and german.has_unpublished_changes
    assert "may not publish" in report.warnings[0]


def test_a_draft_with_an_editors_changes_isnt_published(article, api, cloud, locales, admin):
    translate(cloud, article, admin)
    sync.run(api)
    german = article.get_translation(locales["de"])
    german.title = "Fisch"
    german.save_revision(user=admin)  # an editor's draft on top of the published translation
    Suggestion.objects.all().delete()
    cloud.results.clear()
    translate(cloud, article, admin)
    report = sync.run(api)
    german.refresh_from_db()
    assert german.title == "[de] Fish & Chips"  # still the published one
    assert "an editor's changes" in report.warnings[0]


def test_the_ponyglot_view_offers_it(client, article, api, cloud, monkeypatch, admin):
    from ponyglot.client import Client

    monkeypatch.setattr("wagtail_ponyglot.views._client", lambda: Client(transport=cloud))
    sync.backfill()
    sync.run(api)
    client.force_login(admin)
    key = adapter.external_key(article)
    html = client.get(f"/admin/ponyglot/{key}/").content.decode()
    assert "Publish the translation right away" in html
    cloud.confirm_above = 0
    page = client.post(f"/admin/ponyglot/{key}/translate/", {"languages": ["de"], "publish": "1"})
    assert 'name="publish" value="1"' in page.content.decode()
    client.post(
        f"/admin/ponyglot/{key}/translate/", {"languages": ["de"], "publish": "1", "confirm": "1"}
    )
    [job] = cloud.jobs.values()
    assert (job["publish"], job["publish_as"]) == (True, str(admin.pk))
