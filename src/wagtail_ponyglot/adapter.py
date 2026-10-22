"""Wagtail pages and translatable snippets as Ponyglot units.

A unit is an object in the source language, with all its translations: Wagtail keeps one page
(or snippet) per locale, linked by `translation_key`. Units are `wagtail:page:<translation
key>` and `wagtail:snippet:<app_label.model>:<translation key>`. The source is the *live*
source-language object (drafts aren't translated, like published content in django CMS);
snippets without draft states are always live. Segments are its strings as wagtail-localize
extracts them (segments.py).

Translations are written through wagtail-localize (delivery.py), so editors review them in
its translation editor and publish there: publishing is the approval (signals.py).
"""

from django.apps import apps
from django.utils import translation
from ponyglot.adapters import Adapter, Segment, Unit
from ponyglot.conf import get_config

from . import conf
from . import segments as strings

PAGE_PREFIX = "wagtail:page:"
SNIPPET_PREFIX = "wagtail:snippet:"


def locale_for(language):
    """The Wagtail locale of a language code, or None."""
    from wagtail.models import Locale

    try:
        return Locale.objects.get_for_language(language)
    except (Locale.DoesNotExist, LookupError):
        return None


def is_page(obj_or_model):
    from wagtail.models import Page

    model = obj_or_model if isinstance(obj_or_model, type) else type(obj_or_model)
    return issubclass(model, Page)


def has_drafts(obj_or_model):
    """Pages and snippets with draft states get draft revisions; others save live."""
    from wagtail.models import DraftStateMixin

    model = obj_or_model if isinstance(obj_or_model, type) else type(obj_or_model)
    return issubclass(model, DraftStateMixin)


def is_live(obj):
    return getattr(obj, "live", True) and not getattr(obj, "alias_of_id", None)


def snippet_models():
    """Translatable snippet models (wagtail-localize translates them), as configured."""
    from wagtail.models import TranslatableMixin
    from wagtail.snippets.models import get_snippet_models

    selected = conf.snippets()
    return [
        model
        for model in get_snippet_models()
        if issubclass(model, TranslatableMixin)
        and (selected is None or model._meta.label_lower in selected)
    ]


class WagtailAdapter(Adapter):
    name = "wagtail"
    # An object's translation is saved as one draft per language. wagtail-localize's editor
    # doesn't show Ponyglot's QA findings, so translations with QA errors stay in the cloud
    # for review (no "qa_errors").
    capabilities = frozenset({"whole_unit"})
    applied_status = "drafted"  # approved when the translation is published (or saved)
    overview_order = 20

    # --- Which objects -----------------------------------------------------------------------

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

    def snippets(self, model):
        locale = self.source_locale()
        objects = model._default_manager.filter(locale=locale) if locale else model.objects.none()
        return objects.filter(live=True) if has_drafts(model) else objects

    def iter_objects(self):
        yield from self.pages().specific().iterator()
        for model in snippet_models():
            yield from self.snippets(model).order_by("pk").iterator()

    def owner_models(self):
        return []  # deletions are handled in signals.py (objects per locale share the unit)

    # --- Identity ---------------------------------------------------------------------------

    def external_key(self, obj):
        if is_page(obj):
            return f"{PAGE_PREFIX}{obj.translation_key}"
        return f"{SNIPPET_PREFIX}{obj._meta.label_lower}:{obj.translation_key}"

    def get_object(self, external_key):
        """The source-language object of a unit (live or not), or None."""
        from django.core.exceptions import ValidationError

        try:
            return self._get_object(external_key)
        except (ValidationError, ValueError):  # not a translation key (a hand-written URL)
            return None

    def _get_object(self, external_key):
        locale = self.source_locale()
        if locale is None:
            return None
        if external_key.startswith(PAGE_PREFIX):
            from wagtail.models import Page

            page = (
                Page.objects.filter(
                    translation_key=external_key.removeprefix(PAGE_PREFIX),
                    locale=locale,
                    alias_of__isnull=True,
                )
                .exclude(depth=1)
                .first()
            )
            return page.specific if page is not None else None
        if external_key.startswith(SNIPPET_PREFIX):
            try:
                label, key = external_key.removeprefix(SNIPPET_PREFIX).rsplit(":", 1)
                model = apps.get_model(label)
            except (ValueError, LookupError):
                return None
            if model not in snippet_models():
                return None
            return model._default_manager.filter(translation_key=key, locale=locale).first()
        return None

    def content_kinds(self):
        return [(PAGE_PREFIX, "Wagtail pages")] + [
            (f"{SNIPPET_PREFIX}{model._meta.label_lower}:", str(model._meta.verbose_name_plural))
            for model in snippet_models()
        ]

    def translation_url(self, external_key):
        """The Ponyglot view of the object in the Wagtail admin."""
        from django.urls import reverse

        if self.get_object(external_key) is None:
            return ""
        return reverse("wagtail_ponyglot:status", args=[external_key])

    def edit_url(self, obj):
        from wagtail.admin.admin_url_finder import AdminURLFinder

        return AdminURLFinder().get_edit_url(obj) or ""

    # --- Snapshots --------------------------------------------------------------------------

    def snapshot(self, obj):
        if not is_live(obj):
            return None
        if is_page(obj):
            obj = obj.specific
        sources = [s for s in strings.extract(obj) if s.path != strings.SLUG_PATH]
        if not sources:
            return None
        existing = self.existing_translations(obj)
        segments = [
            Segment(
                key=source.key,
                text=source.text,
                format=source.format,
                field=source.field,
                kind=source.kind,
                max_length=self._max_length(obj, source),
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
            external_key=self.external_key(obj),
            adapter=self.name,
            source_language=get_config().source_language,
            segments=segments,
            label=self.label(obj),
            path=self.path(obj),
            writable_languages=self.unit_writable_languages(),
            metadata={"model": obj._meta.label_lower},
        )

    def label(self, obj):
        with translation.override(get_config().source_language):
            return str(obj)[:500]

    def existing_translations(self, obj):
        """`{language: {(path, source data): text}}` from the live translations'
        wagtail-localize strings: imported as approved on the first push, so nothing is
        translated twice."""
        from wagtail_localize.models import StringTranslation

        result = {}
        for language in self.target_languages():
            locale = locale_for(language)
            target = obj.get_translation_or_none(locale) if locale else None
            if target is None or not is_live(target):
                continue
            rows = StringTranslation.objects.filter(
                locale=locale,
                context__object_id=obj.translation_key,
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

    def _max_length(self, obj, source):
        if "." in source.path:
            return None
        try:
            return getattr(type(obj)._meta.get_field(source.path), "max_length", None)
        except Exception:  # noqa: BLE001 (not a model field)
            return None

    def path(self, obj):
        if not is_page(obj):
            return ""
        page = obj
        try:
            with translation.override(get_config().source_language):
                return page.get_url() or ""
        except Exception:  # noqa: BLE001 (a broken URL must not stop the sync)
            return ""

    # --- Used by the core's suggestions ("apply") and delivery ------------------------------

    def source_strings(self, obj):
        return {source.key: source for source in strings.extract(obj)}

    def source_value(self, obj, key):
        source = self.source_strings(obj).get(key)
        return source.text if source else None

    def field_format(self, obj, key, value=None):
        source = self.source_strings(obj).get(key)
        return source.format if source else "plain"

    def target_value(self, obj, key, language):
        from wagtail_localize.models import StringTranslation

        source = self.source_strings(obj).get(key)
        locale = locale_for(language)
        if source is None or locale is None:
            return None
        data = (
            StringTranslation.objects.filter(
                locale=locale,
                context__object_id=obj.translation_key,
                context__path=source.path,
                translation_of__data=source.data,
            )
            .values_list("data", flat=True)
            .first()
        )
        return strings.to_text(data) if data is not None else None

    def status_after_write(self, obj):
        return self.applied_status

    def can_publish(self, user, obj, language=None):
        """Publishing right away on request (ponyglot.publishing): pages and snippets with
        draft states, for editors Wagtail lets publish them (the translation, if it exists)."""
        if not (user and user.is_active and has_drafts(obj)):
            return False
        locale = locale_for(language) if language else None
        target = obj.get_translation_or_none(locale) if locale else None
        if is_page(obj):
            return (target or obj).permissions_for_user(user).can_publish()
        meta = obj._meta
        return user.has_perm(f"{meta.app_label}.publish_{meta.model_name}")

    def deliver(self, results):
        from .delivery import deliver

        return deliver(self, results)

    def write(self, obj, language, values):
        """An editor's explicit "apply" in the suggestions admin: written into the draft even
        over an editor's own strings."""
        from .delivery import write_values

        write_values(obj, language, values, force=True)
