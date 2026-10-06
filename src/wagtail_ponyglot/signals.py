"""Page and snippet changes → sync and review outcomes.

- Publishing or unpublishing a source-language page (or snippet with draft states) marks its
  unit for the next sync; saving a source-language snippet without draft states does too.
- Publishing a translation is the approval (saving one, for snippets without draft states):
  the translations written into it are reported as approved, with the editor's final text
  where they changed it in wagtail-localize's editor.
- Deleting the source-language object deletes the unit; deleting a translation rejects the
  translations waiting in it.
"""

from django.utils import timezone
from ponyglot import state
from ponyglot.conf import get_config
from ponyglot.models import Suggestion, SuggestionStatus

from .adapter import has_drafts, is_page, locale_for, snippet_models


def _adapter():
    from ponyglot.adapters import registry

    return registry.get("wagtail")


def _tracked(obj):
    if is_page(obj):
        return obj.depth > 1
    return type(obj) in snippet_models()


def _language(obj):
    """The configured language code of an object's locale, or None."""
    for code in get_config().languages:
        locale = locale_for(code)
        if locale is not None and locale.pk == obj.locale_id:
            return code
    return None


def _is_source(obj):
    return _language(obj) == get_config().source_language


def _drafted(obj, language):
    return Suggestion.objects.filter(
        external_key=_adapter().external_key(obj),
        language=language,
        status=SuggestionStatus.DRAFTED,
    )


def published(sender, instance, **kwargs):
    """Pages (`page_published`) and snippets with draft states (`published`)."""
    if not _tracked(instance):
        return
    if _is_source(instance):
        state.mark_dirty(_adapter(), instance)
        return
    language = _language(instance)
    if language is not None:
        approve(instance, language)


def unpublished(sender, instance, **kwargs):
    if _tracked(instance) and _is_source(instance):
        state.mark_dirty(_adapter(), instance)  # no live source: the unit is removed


def saved(sender, instance, raw=False, **kwargs):
    """Snippets without draft states: saving is publishing."""
    if raw or is_page(instance) or has_drafts(instance) or not _tracked(instance):
        return
    published(sender, instance)


def approve(obj, language):
    """The translation was published: report what the editor approved."""
    adapter = _adapter()
    source = adapter.get_object(adapter.external_key(obj))
    now = timezone.now()
    for suggestion in _drafted(obj, language):
        text = adapter.target_value(source, suggestion.field, language) if source else None
        if text is None:  # the string is gone
            suggestion.status = SuggestionStatus.REJECTED
        else:
            suggestion.status = SuggestionStatus.APPLIED
            if text != suggestion.text:
                suggestion.final_text = text
        suggestion.decided_at = now
        suggestion.save(update_fields=["status", "final_text", "decided_at"])


def deleted(sender, instance, **kwargs):
    from wagtail.models import TranslatableMixin

    if not isinstance(instance, TranslatableMixin) or not _tracked(instance):
        return
    if _is_source(instance):
        state.mark_deleted(_adapter(), instance)
        return
    language = _language(instance)
    if language is not None:
        _drafted(instance, language).update(
            status=SuggestionStatus.REJECTED, decided_at=timezone.now()
        )
