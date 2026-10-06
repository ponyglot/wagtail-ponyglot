import pytest
from ponyglot.client import Client
from ponyglot.testing import FakeCloud
from wagtail.models import Locale, Page
from wagtail.rich_text import RichText

from tests.testapp.models import ArticlePage


@pytest.fixture
def cloud():
    return FakeCloud()


@pytest.fixture
def api(cloud, monkeypatch):
    monkeypatch.setattr("ponyglot.client.time.sleep", lambda seconds: None)
    return Client(transport=cloud)


@pytest.fixture
def locales(db):
    return {
        code: Locale.objects.get_or_create(language_code=code)[0] for code in ("en", "de", "fr")
    }


def publish(page):
    page.save_revision().publish()
    page.refresh_from_db()
    return page.specific


@pytest.fixture
def home(locales):
    """The English home page, translated into German (not into French)."""
    home = Page.objects.get(depth=2).specific
    publish(home.copy_for_translation(locales["de"]))
    return home


@pytest.fixture
def article(home):
    page = home.add_child(
        instance=ArticlePage(
            title="Fish & Chips",
            slug="fish-chips",
            intro='<p>Plans for <a href="https://example.com/teams">teams</a></p>',
            body=[
                ("heading", "Usage"),
                ("paragraph", RichText("<p>Shows your energy usage.</p><p>Cancel any time.</p>")),
            ],
        )
    )
    return publish(page)
