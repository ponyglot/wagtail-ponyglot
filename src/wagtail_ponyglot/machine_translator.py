"""wagtail-localize's "Machine translate" button, answered by Ponyglot.

    WAGTAILLOCALIZE_MACHINE_TRANSLATOR = {
        "CLASS": "wagtail_ponyglot.machine_translator.PonyglotMachineTranslator",
    }

The button fills the empty strings of a translation in wagtail-localize's editor. Ponyglot
answers from the translations it already delivered to this site for the same source text (the
latest one an editor didn't reject; their corrections win), so nothing is sent to an engine
and nothing is billed. Strings Ponyglot hasn't translated yet stay empty: request them in the
object's Ponyglot view (the cloud's translation memory, glossary and QA apply there).
"""

from ponyglot.conf import get_config
from ponyglot.fingerprint import fingerprint
from ponyglot.models import Suggestion, SuggestionStatus
from wagtail_localize.machine_translators.base import BaseMachineTranslator
from wagtail_localize.strings import StringValue

from . import segments as strings


def _language(locale):
    from .adapter import locale_for

    for code in get_config().languages:
        found = locale_for(code)
        if found is not None and found.pk == locale.pk:
            return code
    return None


class PonyglotMachineTranslator(BaseMachineTranslator):
    display_name = "Ponyglot"

    def can_translate(self, source_locale, target_locale):
        source, target = _language(source_locale), _language(target_locale)
        return source == get_config().source_language and target not in (None, source)

    def translate(self, source_locale, target_locale, strings_to_translate):
        language = _language(target_locale)
        result = {}
        if language is None:
            return result
        for value in strings_to_translate:
            text, format = strings.to_text(value.data), strings.text_format(value.data)
            suggestion = (
                Suggestion.objects.filter(
                    language=language, source_fingerprint=fingerprint(text, format)
                )
                .exclude(status__in=[SuggestionStatus.REJECTED, SuggestionStatus.OUTDATED])
                .order_by("-created_at")
                .first()
            )
            if suggestion is None:
                continue
            try:
                result[value] = StringValue(strings.to_data(suggestion.applied_text, format))
            except ValueError:  # not valid inline HTML for wagtail-localize
                continue
        return result
