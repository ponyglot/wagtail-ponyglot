"""Writing translations into Wagtail pages and snippets, through wagtail-localize.

Each translated string becomes a wagtail-localize string translation (machine, tool
"Ponyglot") of the object's source string in its context, so editors see and edit it in
wagtail-localize's translation editor. Then the translated page gets a **draft revision**
built from all its strings; the live page doesn't change until an editor publishes it
(signals.py reports that as the approval). Snippets with draft states work the same way
(without parents or aliases). Snippets without draft states would go live on saving: only
their strings are written, into translations wagtail-localize already synchronises, and an
editor saves them in its editor (the approval); a new one isn't created.

Pages:

- no page in the target locale yet: it's created as a draft (wagtail-localize's
  `create_or_update_translation`, not published). Its parent page must exist in that locale
  already, otherwise the translations wait (nothing is published or copied up the tree):
  parents are written first, and waiting pages are retried once a parent appears;
- a translated page synced by wagtail-localize: a new draft revision, the live page untouched;
- an alias of the source page (wagtail-localize's synchronised trees): converted into its own
  page, still live with the source content it showed, with the translation as its draft;
- a page translated by hand, or whose wagtail-localize sync an editor stopped: not written.
  The translations wait as pending suggestions.

A string an editor translated by hand (manual translation) is never overwritten, except by an
explicit "Apply" (`force`). The slug isn't sent to the cloud: it follows the translated title.
"""

import logging
from collections import defaultdict

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext as _
from ponyglot import publishing
from ponyglot.exclusions import is_excluded
from ponyglot.fingerprint import fingerprint
from ponyglot.models import Suggestion, SuggestionStatus

from . import conf
from . import segments as strings
from .adapter import has_drafts, is_page, locale_for

logger = logging.getLogger(__name__)
TOOL_NAME = "Ponyglot"


class NotWritten(Exception):
    """The draft can't be saved now; the translations wait as suggestions."""


def service_user():
    """The user that authors drafts and string translations."""
    User = get_user_model()
    user, created = User._default_manager.get_or_create(
        **{User.USERNAME_FIELD: conf.username()}, defaults={"is_active": False}
    )
    if created:
        user.set_unusable_password()
        user.save()
    return user


def deliver(adapter, results):
    """Store results as suggestions; write each object × language into a draft."""
    handled, groups = [], defaultdict(list)
    for result in results:
        obj = adapter.get_object(result["unit"])
        if obj is None or is_excluded(result["unit"], result["language"]):
            handled.append(result["id"])
        else:
            groups[(result["unit"], result["language"])].append((obj, result))
    # Parents first: a translated page needs its parent in the same locale.
    for (_key, language), items in sorted(groups.items(), key=lambda group: _depth(group[1][0][0])):
        obj = items[0][0]
        with transaction.atomic():
            fresh = [s for s in (_store(adapter, result) for _obj, result in items) if s]
            if fresh:
                untouched = _untouched(obj, language)
                write(adapter, obj, language, fresh)
                results = [result for _obj, result in items]
                publish_requested(adapter, obj, language, results, untouched)
        handled += [result["id"] for _obj, result in items]
    retry_waiting(adapter)
    return handled


def _untouched(obj, language):
    """Whether the translation has no draft changes but this connector's (before writing)."""
    locale = locale_for(language)
    target = obj.get_translation_or_none(locale) if locale else None
    if target is None or not has_drafts(target) or not target.has_unpublished_changes:
        return True
    revision = target.get_latest_revision()
    return revision is not None and revision.user_id == service_user().pk


def publish_requested(adapter, obj, language, results, untouched):
    """Publish the translation as the editor who asked for it (ponyglot.publishing), if its
    draft holds only these translations; otherwise it stays a draft and the sync report says
    why."""
    user, reason = publishing.editor(results)
    if user is None:
        if reason:
            publishing.not_published(adapter.external_key(obj), language, reason)
        return
    key = adapter.external_key(obj)
    ids = [result["id"] for result in results]
    drafted = Suggestion.objects.filter(result_id__in=ids, status=SuggestionStatus.DRAFTED)
    target = obj.get_translation_or_none(locale_for(language))
    if not has_drafts(obj):
        reason = _("an editor saves translations of this snippet")
    elif target is None or not drafted.exists():
        reason = _("not written (translated by hand, or the parent page isn't translated)")
    elif not untouched:
        reason = _("the draft has an editor's changes")
    elif publishing.others_waiting(key, language, ids):
        reason = _("the draft holds other translations waiting for review")
    elif not adapter.can_publish(user, obj, language):
        reason = _("the editor may not publish it (any more)")
    elif is_page(target) and target.get_parent().depth > 1 and not target.get_parent().live:
        reason = _("its parent page isn't live in this language")
    if reason:
        publishing.not_published(key, language, reason)
        return
    revision = target.get_latest_revision()
    try:
        with transaction.atomic():
            # Before publishing: publishing a translation reports its drafted texts as approved.
            publishing.mark(drafted, user)
            revision.publish(user=user)
    except Exception as error:  # noqa: BLE001 (e.g. a validation error; the draft stays)
        publishing.not_published(key, language, str(error) or type(error).__name__)


def retry_waiting(adapter):
    """Write pending translations that couldn't be written before, once they can: pages whose
    parent is translated now, snippets without draft states that are translated now."""
    waiting = defaultdict(list)
    pending = Suggestion.objects.filter(adapter=adapter.name, status=SuggestionStatus.PENDING)
    for suggestion in pending:
        waiting[(suggestion.external_key, suggestion.language)].append(suggestion)
    objects = {key: adapter.get_object(key) for key in {key for key, _language in waiting}}
    for (key, language), suggestions in sorted(
        waiting.items(), key=lambda item: _depth(objects[item[0][0]])
    ):
        obj, locale = objects[key], locale_for(language)
        if obj is None or locale is None or not _writable_now(obj, locale):
            continue
        with transaction.atomic():
            write(adapter, obj, language, suggestions)


def _depth(obj):
    return getattr(obj, "depth", 0) or 0


def write(adapter, obj, language, suggestions):
    """Write suggestions whose source is current into the object's draft; mark them drafted.
    Suggestions for a source that changed meanwhile become outdated (translated again)."""
    sources = adapter.source_strings(obj)
    current, now = [], timezone.now()
    for suggestion in suggestions:
        source = sources.get(suggestion.field)
        if source is None or fingerprint(source.text, source.format) != (
            suggestion.source_fingerprint
        ):
            suggestion.status = SuggestionStatus.OUTDATED
            suggestion.decided_at = now
            suggestion.save(update_fields=["status", "decided_at"])
        else:
            current.append(suggestion)
    written = write_values(obj, language, {s.field: s.text for s in current})
    Suggestion.objects.filter(pk__in=[s.pk for s in current if s.field in written]).update(
        status=SuggestionStatus.DRAFTED
    )


def _writable_now(obj, locale):
    target = obj.get_translation_or_none(locale)
    if is_page(obj):
        if target is not None:
            return False  # it was written, or isn't writable (by hand)
        parent = obj.get_parent()
        return parent.depth == 1 or parent.get_translation_or_none(locale) is not None
    return target is not None and not has_drafts(obj)


def write_values(obj, language, values, *, force=False):
    """Write `{segment key: text}` and save the object's draft in `language`. Returns the keys
    written; empty if nothing could be (they stay pending)."""
    from wagtail_localize.models import Translation, TranslationSource

    locale = locale_for(language)
    if locale is None:
        return set()
    source, _ = TranslationSource.update_or_create_from_instance(obj)
    target = obj.get_translation_or_none(locale)
    translation = Translation.objects.filter(source=source, target_locale=locale).first()
    synced = translation is not None and translation.enabled
    alias = target is not None and getattr(target, "alias_of_id", None)
    if target is not None and not alias and not synced and not force:
        return set()  # translated by hand, or its wagtail-localize sync was stopped
    if target is None and not has_drafts(obj):
        return set()  # creating it would publish it
    try:
        with transaction.atomic():
            written = _write_strings(source, locale, values, force=force)
            if not written:
                return set()
            if translation is None:
                Translation.objects.create(source=source, target_locale=locale)
            elif not translation.enabled:
                translation.enabled = True
                translation.save(update_fields=["enabled"])
            if has_drafts(obj):
                _save_draft(source, locale, target)
    except NotWritten as reason:
        logger.info("Translation of %s into %s waits: %s", obj, language, reason)
        return set()
    return written


def _write_strings(source, locale, values, *, force):
    stored = strings.stored(source)
    written = set()
    for key, text in values.items():
        if key not in stored:
            continue
        item, segment = stored[key]
        try:
            data = strings.to_data(text, item.format)
        except ValueError:  # markup wagtail-localize doesn't allow in strings
            logger.warning("Translation of %s isn't valid inline HTML: not written", key)
            continue
        if _set_string(segment, locale, data, force=force):
            written.add(key)
    title = next((stored[key] for key in written if stored[key][0].path == "title"), None)
    slug = next((item for item in stored.values() if item[0].path == strings.SLUG_PATH), None)
    if title is not None and slug is not None:
        text = strings.to_text(strings.to_data(values[title[0].key], title[0].format))
        value = slugify(text, allow_unicode=_unicode_slugs())
        if value:
            _set_string(slug[1], locale, strings.to_data(value, "plain"), force=force)
    return written


def _set_string(segment, locale, data, *, force):
    """Store a machine translation of one string, unless an editor translated it by hand."""
    from wagtail_localize.models import StringTranslation

    existing = StringTranslation.objects.filter(
        translation_of=segment.string, locale=locale, context=segment.context
    ).first()
    if existing is None:
        StringTranslation.objects.create(
            translation_of=segment.string,
            locale=locale,
            context=segment.context,
            data=data,
            translation_type=StringTranslation.TRANSLATION_TYPE_MACHINE,
            tool_name=TOOL_NAME,
        )
        return True
    if existing.data == data:
        return True
    if existing.translation_type == StringTranslation.TRANSLATION_TYPE_MANUAL and not force:
        return False
    existing.data = data
    existing.translation_type = StringTranslation.TRANSLATION_TYPE_MACHINE
    existing.tool_name = TOOL_NAME
    existing.last_translated_by = None
    existing.has_error = False
    existing.field_error = ""
    existing.save()
    return True


def _unicode_slugs():
    from django.conf import settings

    return getattr(settings, "WAGTAIL_ALLOW_UNICODE_SLUGS", True)


def _save_draft(source, locale, target):
    """A draft revision of the translated page from all its strings; never published."""
    from wagtail.actions.copy_for_translation import ParentNotTranslatedError
    from wagtail.coreutils import find_available_slug

    user = service_user()
    if target is None:
        try:
            source.create_or_update_translation(
                locale, user=user, publish=False, copy_parent_pages=False, fallback=True
            )
        except ParentNotTranslatedError as error:
            raise NotWritten("the parent page isn't translated yet") from error
        except ValidationError as error:
            raise NotWritten(error) from error
        return
    if getattr(target, "alias_of_id", None):
        # Its own page from now on; live it still shows the source content it showed.
        target = target.specific
        target.alias_of_id = None
        target.save(update_fields=["alias_of_id"], clean=False)
        target.save_revision(user=user, changed=False, clean=False)
    instance = source.get_ephemeral_translated_instance(locale, fallback=True)
    if is_page(instance):
        instance.slug = find_available_slug(
            instance.get_parent(), slugify(instance.slug), ignore_page_id=instance.pk
        )
    try:
        instance.save_revision(user=user, log_action=True)
    except ValidationError as error:
        raise NotWritten(error) from error


def _store(adapter, result):
    """A pending suggestion for the result (superseding older ones), or None if known."""
    if Suggestion.objects.filter(result_id=result["id"]).exists():
        return None
    Suggestion.objects.filter(
        external_key=result["unit"],
        field=result["key"],
        language=result["language"],
        status__in=[SuggestionStatus.PENDING, SuggestionStatus.DRAFTED],
    ).update(status=SuggestionStatus.SUPERSEDED, decided_at=timezone.now())
    return Suggestion.objects.create(
        result_id=result["id"],
        adapter=adapter.name,
        external_key=result["unit"],
        field=result["key"],
        language=result["language"],
        text=result["text"],
        format=result.get("format") or "plain",
        source_fingerprint=result.get("source_fingerprint", ""),
        origin=result.get("origin", ""),
        qa=result.get("qa") or [],
    )
