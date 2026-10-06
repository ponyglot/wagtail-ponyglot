"""Wagtail pages as Ponyglot units.

A unit is a page in the source language, with all its translations: Wagtail keeps one page per
locale, linked by `translation_key`; the unit is `wagtail:page:<translation_key>`. The source
is the *live* source-language page (drafts aren't translated, like published content in
django CMS). Segments are its strings as wagtail-localize extracts them (segments.py).

Translations are written through wagtail-localize (delivery.py), so editors review them in
its translation editor and publish there: publishing is the approval (signals.py).
"""

from django.utils import translation
from ponyglot.adapters import Adapter, Segment, Unit
from ponyglot.conf import get_config

from . import segments as strings

PREFIX = "wagtail:page:"


def locale_for(language):
    """The Wagtail locale of a language code, or None."""
    from wagtail.models import Locale

    try:
        return Locale.objects.get_for_language(language)
    except (Locale.DoesNotExist, LookupError):
        return None


class WagtailAdapter(Adapter):
    name = "wagtail"
    # A page's translation is saved as one draft per language. wagtail-localize's editor
    # doesn't show Ponyglot's QA findings, so translations with QA errors stay in the cloud
    # for review (no "qa_errors").
    capabilities = frozenset({"whole_unit"})
    applied_status = "drafted"  # approved when the translated page is published
    overview_order = 20

    # --- Which pages ------------------------------------------------------------------------

    def source_locale(self):
        return locale_for(get_config().source_language)

    def pages(self):
        from wagtail.models import Page

        locale = self.source_locale()
        if locale is None:
            return Page.objects.none()
        return (
            Page.objects.live()
            .filter(locale=locale, depth__gt=1, alias_of__isnull=True)
            .order_by("path")
        )

    def iter_objects(self):
        yield from self.pages().specific().iterator()

    def owner_models(self):
        return []  # deletions are handled in signals.py (a page per locale shares the unit)

    # --- Identity ---------------------------------------------------------------------------

    def external_key(self, page):
        return f"{PREFIX}{page.translation_key}"

    def get_object(self, external_key):
        """The live or draft source-language page of a unit, or None."""
        from wagtail.models import Page

        if not external_key.startswith(PREFIX):
            return None
        locale = self.source_locale()
        if locale is None:
            return None
        page = (
            Page.objects.filter(
                translation_key=external_key.removeprefix(PREFIX),
                locale=locale,
                alias_of__isnull=True,
            )
            .exclude(depth=1)
            .first()
        )
        return page.specific if page is not None else None

    def content_kinds(self):
        return [(PREFIX, "Wagtail pages")]

    def translation_url(self, external_key):
        """The source page in the Wagtail admin (its translations are reached from there)."""
        from django.urls import NoReverseMatch, reverse

        page = self.get_object(external_key)
        if page is None:
            return ""
        try:
            return reverse("wagtailadmin_pages:edit", args=[page.pk])
        except NoReverseMatch:
            return ""

    # --- Snapshots --------------------------------------------------------------------------

    def snapshot(self, page):
        if not page.live or page.alias_of_id:
            return None
        page = page.specific
        sources = [s for s in strings.extract(page) if s.path != strings.SLUG_PATH]
        if not sources:
            return None
        existing = self.existing_translations(page)
        segments = [
            Segment(
                key=source.key,
                text=source.text,
                format=source.format,
                field=source.field,
                kind=source.kind,
                max_length=self._max_length(page, source),
                translations={
                    language: texts[(source.path, source.data)]
                    for language, texts in existing.items()
                    if (source.path, source.data) in texts
                }
                or None,
                position=source.order,
            )
            for source in sources
        ]
        return Unit(
            external_key=self.external_key(page),
            adapter=self.name,
            source_language=get_config().source_language,
            segments=segments,
            label=page.title,
            path=self.path(page),
            writable_languages=self.unit_writable_languages(),
            metadata={"model": page._meta.label_lower},
        )

    def existing_translations(self, page):
        """`{language: {(path, source data): text}}` from the live translated pages'
        wagtail-localize strings: imported as approved on the first push, so nothing is
        translated twice."""
        from wagtail_localize.models import StringTranslation

        result = {}
        for language in self.target_languages():
            locale = locale_for(language)
            target = page.get_translation_or_none(locale) if locale else None
            if target is None or not target.live:
                continue
            rows = StringTranslation.objects.filter(
                locale=locale,
                context__object_id=page.translation_key,
                has_error=False,
            ).values_list("context__path", "translation_of__data", "data")
            texts = {(path, source): strings.to_text(data) for path, source, data in rows}
            if texts:
                result[language] = texts
        return result

    def target_languages(self):
        source = get_config().source_language
        return [code for code in get_config().languages if code != source]

    def unit_writable_languages(self):
        """Only languages with a Wagtail locale can be written."""
        return [code for code in self.target_languages() if locale_for(code) is not None]

    def _max_length(self, page, source):
        if "." in source.path:
            return None
        try:
            return getattr(type(page)._meta.get_field(source.path), "max_length", None)
        except Exception:  # noqa: BLE001 (not a model field)
            return None

    def path(self, page):
        try:
            with translation.override(get_config().source_language):
                return page.get_url() or ""
        except Exception:  # noqa: BLE001 (a broken URL must not stop the sync)
            return ""

    # --- Used by the core's suggestions ("apply") and delivery ------------------------------

    def source_strings(self, page):
        return {source.key: source for source in strings.extract(page)}

    def source_value(self, page, key):
        source = self.source_strings(page).get(key)
        return source.text if source else None

    def field_format(self, page, key, value=None):
        source = self.source_strings(page).get(key)
        return source.format if source else "plain"

    def target_value(self, page, key, language):
        from wagtail_localize.models import StringTranslation

        source = self.source_strings(page).get(key)
        locale = locale_for(language)
        if source is None or locale is None:
            return None
        data = (
            StringTranslation.objects.filter(
                locale=locale,
                context__object_id=page.translation_key,
                context__path=source.path,
                translation_of__data=source.data,
            )
            .values_list("data", flat=True)
            .first()
        )
        return strings.to_text(data) if data is not None else None

    def status_after_write(self, page):
        return self.applied_status

    def deliver(self, results):
        from .delivery import deliver

        return deliver(self, results)

    def write(self, page, language, values):
        """An editor's explicit "apply" in the suggestions admin: written into the draft even
        over an editor's own strings."""
        from .delivery import write_values

        write_values(page, language, values, force=True)
