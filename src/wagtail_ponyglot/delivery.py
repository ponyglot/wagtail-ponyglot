"""Writing translations into Wagtail pages, through wagtail-localize.

Each translated string becomes a wagtail-localize string translation (machine, tool
"Ponyglot") of the page's source string in its context, so editors see and edit it in
wagtail-localize's translation editor. Then the translated page gets a **draft revision**
built from all its strings; the live page doesn't change until an editor publishes it
(signals.py reports that as the approval):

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
from ponyglot.exclusions import is_excluded
from ponyglot.fingerprint import fingerprint
from ponyglot.models import Suggestion, SuggestionStatus

from . import conf
from . import segments as strings
from .adapter import locale_for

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
    """Store results as suggestions; write each page × language into a draft."""
    handled, groups = [], defaultdict(list)
    for result in results:
        page = adapter.get_object(result["unit"])
        if page is None or is_excluded(result["unit"], result["language"]):
            handled.append(result["id"])
        else:
            groups[(result["unit"], result["language"])].append((page, result))
    # Parents first: a translated page needs its parent in the same locale.
    for (_, language), items in sorted(groups.items(), key=lambda group: group[1][0][0].depth):
        page = items[0][0]
        with transaction.atomic():
            fresh = [s for s in (_store(adapter, result) for _, result in items) if s]
            if fresh:
                write(adapter, page, language, fresh)
        handled += [result["id"] for _, result in items]
    retry_waiting(adapter)
    return handled


def retry_waiting(adapter):
    """Write pending translations of pages that had no translated parent, once it exists."""
    waiting = defaultdict(list)
    pending = Suggestion.objects.filter(adapter=adapter.name, status=SuggestionStatus.PENDING)
    for suggestion in pending:
        waiting[(suggestion.external_key, suggestion.language)].append(suggestion)
    pages = {key: adapter.get_object(key) for key in {key for key, _language in waiting}}
    for (key, language), suggestions in sorted(
        waiting.items(), key=lambda item: pages[item[0][0]].depth if pages[item[0][0]] else 0
    ):
        page, locale = pages[key], locale_for(language)
        if page is None or locale is None or page.get_translation_or_none(locale) is not None:
            continue  # only pages still missing in that locale
        parent = page.get_parent()
        if parent.depth > 1 and parent.get_translation_or_none(locale) is None:
            continue
        with transaction.atomic():
            write(adapter, page, language, suggestions)


def write(adapter, page, language, suggestions):
    """Write suggestions whose source is current into the page's draft; mark them drafted.
    Suggestions for a source that changed meanwhile become outdated (translated again)."""
    sources = adapter.source_strings(page)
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
    written = write_values(page, language, {s.field: s.text for s in current})
    Suggestion.objects.filter(pk__in=[s.pk for s in current if s.field in written]).update(
        status=SuggestionStatus.DRAFTED
    )


def write_values(page, language, values, *, force=False):
    """Write `{segment key: text}` and save the page's draft in `language`. Returns the keys
    written; empty if nothing could be (they stay pending)."""
    from wagtail_localize.models import Translation, TranslationSource

    locale = locale_for(language)
    if locale is None:
        return set()
    source, _ = TranslationSource.update_or_create_from_instance(page)
    target = page.get_translation_or_none(locale)
    translation = Translation.objects.filter(source=source, target_locale=locale).first()
    synced = translation is not None and translation.enabled
    if target is not None and not target.alias_of_id and not synced and not force:
        return set()  # translated by hand, or its wagtail-localize sync was stopped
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
            _save_draft(source, locale, target)
    except NotWritten as reason:
        logger.info("Translation of %s into %s waits: %s", page, language, reason)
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
    if target.alias_of_id:
        # Its own page from now on; live it still shows the source content it showed.
        target = target.specific
        target.alias_of_id = None
        target.save(update_fields=["alias_of_id"], clean=False)
        target.save_revision(user=user, changed=False, clean=False)
    instance = source.get_ephemeral_translated_instance(locale, fallback=True)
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
