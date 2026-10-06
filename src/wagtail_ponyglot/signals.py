"""Page changes → sync and review outcomes.

- Publishing or unpublishing a source-language page marks its unit for the next sync.
- Publishing a translated page is the approval: the translations written into its draft are
  reported as approved, with the editor's final text where they changed it in
  wagtail-localize's editor.
- Deleting the source-language page deletes the unit; deleting a translated page rejects the
  translations waiting in its draft.
"""

from django.utils import timezone
from ponyglot import state
from ponyglot.conf import get_config
from ponyglot.models import Suggestion, SuggestionStatus

from .adapter import PREFIX, locale_for


def _adapter():
    from ponyglot.adapters import registry

    return registry.get("wagtail")


def _language(page):
    """The configured language code of a page's locale, or None."""
    for code in get_config().languages:
        locale = locale_for(code)
        if locale is not None and locale.pk == page.locale_id:
            return code
    return None


def _is_source(page):
    return _language(page) == get_config().source_language


def _drafted(page, language):
    return Suggestion.objects.filter(
        external_key=f"{PREFIX}{page.translation_key}",
        language=language,
        status=SuggestionStatus.DRAFTED,
    )


def published(sender, instance, **kwargs):
    page = instance
    if page.depth == 1:
        return
    if _is_source(page):
        state.mark_dirty(_adapter(), page)
        return
    language = _language(page)
    if language is not None:
        approve(page, language)


def unpublished(sender, instance, **kwargs):
    if instance.depth > 1 and _is_source(instance):
        state.mark_dirty(_adapter(), instance)  # no live source: the unit is removed


def approve(page, language):
    """The translated page was published: report what the editor approved."""
    adapter = _adapter()
    source = adapter.get_object(f"{PREFIX}{page.translation_key}")
    now = timezone.now()
    for suggestion in _drafted(page, language):
        text = adapter.target_value(source, suggestion.field, language) if source else None
        if text is None:  # the string is gone from the page
            suggestion.status = SuggestionStatus.REJECTED
        else:
            suggestion.status = SuggestionStatus.APPLIED
            if text != suggestion.text:
                suggestion.final_text = text
        suggestion.decided_at = now
        suggestion.save(update_fields=["status", "final_text", "decided_at"])


def page_deleted(sender, instance, **kwargs):
    from wagtail.models import Page

    if not isinstance(instance, Page) or instance.depth == 1:
        return
    if _is_source(instance):
        state.mark_deleted(_adapter(), instance)
        return
    language = _language(instance)
    if language is not None:
        _drafted(instance, language).update(
            status=SuggestionStatus.REJECTED, decided_at=timezone.now()
        )
