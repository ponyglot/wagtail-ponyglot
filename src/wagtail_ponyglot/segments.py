"""A page's translatable strings as segments, through wagtail-localize's extraction.

wagtail-localize splits a page into strings: model fields (`title`, `search_description`),
StreamField blocks by block UUID (`body.<uuid>.heading`), and rich text into inline-HTML
strings, one per paragraph or list item, with link attributes replaced by ids
(`<a id="a1">`). A segment is one string. Its key is the string's content path; further
strings at the same path (the paragraphs of one rich text) get `#2`, `#3`, … in their order.
Keys don't depend on the text, so an edited paragraph is *stale* rather than new.

Strings are inline HTML. Strings without tags go to the cloud as plain text (entities
decoded, like `&amp;` → `&`) and come back through `StringValue.from_plaintext`; strings with
tags go as `html`.
"""

import hashlib
from collections import Counter
from dataclasses import dataclass

from ponyglot.adapters import kind_for
from wagtail_localize.strings import StringValue

SLUG_PATH = "slug"  # derived from the translated title instead (engines translate slugs poorly)
MAX_KEY = 255  # suggestions store keys in 255 characters
KINDS = {"search_description": "meta_description", "seo_title": "title"}


@dataclass
class Source:
    """One source string of a page."""

    key: str
    path: str
    data: str  # wagtail-localize's inline HTML
    order: int

    @property
    def format(self):
        return text_format(self.data)

    @property
    def text(self):
        return to_text(self.data)

    @property
    def field(self):
        return self.path.split(".", 1)[0]

    @property
    def kind(self):
        last = self.path.rsplit(".", 1)[-1]
        return KINDS.get(last) or KINDS.get(self.field) or kind_for(last) or kind_for(self.field)


def text_format(data):
    return "html" if "<" in data else "plain"


def to_text(data):
    """The text sent to the cloud for a string."""
    return data if text_format(data) == "html" else StringValue(data).render_text()


def to_data(text, format):
    """wagtail-localize's string data for a translation that came back as `text`."""
    if format == "html":
        return StringValue.from_translated_html(text).data
    return StringValue.from_plaintext(text).data


def keyed(items):
    """`[(path, data, order)]` → `[Source]` with keys, in order."""
    seen = Counter()
    sources = []
    for path, data, order in sorted(items, key=lambda item: item[2]):
        seen[path] += 1
        key = path if seen[path] == 1 else f"{path}#{seen[path]}"
        if len(key) > MAX_KEY:
            key = "h:" + hashlib.sha256(key.encode()).hexdigest()
        sources.append(Source(key, path, data, order))
    return sources


def extract(instance):
    """The strings of a page (or snippet) as it is now, without touching the database."""
    from wagtail_localize.segments import StringSegmentValue
    from wagtail_localize.segments.extract import extract_segments

    return keyed(
        (value.path, value.string.data, value.order)
        for value in extract_segments(instance)
        if isinstance(value, StringSegmentValue)
    )


def stored(source):
    """The strings of a wagtail-localize `TranslationSource`: `{key: (Source, StringSegment)}`."""
    segments = list(source.stringsegment_set.select_related("string", "context"))
    by_order = {segment.order: segment for segment in segments}
    return {
        item.key: (item, by_order[item.order])
        for item in keyed((s.context.path, s.string.data, s.order) for s in segments)
    }
