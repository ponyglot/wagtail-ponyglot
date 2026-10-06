# wagtail-ponyglot

Wagtail connector for Ponyglot: translate pages through **wagtail-localize** with glossary,
translation memory and delta sync. Translations arrive as **drafts** in wagtail-localize's
translation editor; nothing is published until an editor publishes it.

**Early access, alpha.** Requires Python 3.10+, Django 5.2+, Wagtail 7+, wagtail-localize
1.12+ and the `ponyglot` core. See https://ponyglot.app.

## Install

```sh
pip install wagtail-ponyglot
```

```python
INSTALLED_APPS += [
    "wagtail_localize",
    "wagtail_localize.locales",  # replaces wagtail.locales
    "ponyglot",
    "wagtail_ponyglot",
    # "ponyglot.contrib.modeltranslation",   # models translated with (wagtail-)modeltranslation
]
WAGTAIL_I18N_ENABLED = True
WAGTAIL_CONTENT_LANGUAGES = LANGUAGES = [("en", "English"), ("de", "German"), ("fr", "French")]
PONYGLOT = {
    "API_KEY": env("PONYGLOT_API_KEY"),
    "SOURCE_LANGUAGE": "en",
}
```

Create a Wagtail locale for each language (*Settings → Locales*), then:

```sh
python manage.py migrate
python manage.py ponyglot check
python manage.py ponyglot backfill     # first push of all live pages
```

Run `python manage.py ponyglot sync` periodically (cron, or `--loop 60` as a worker).

## What is translated

Every **live page in the source language**. Wagtail keeps one page per locale, linked by
`translation_key`; a unit is `wagtail:page:<translation_key>`. Drafts aren't sent: publishing
a source page sends its new content with the next sync.

The texts are the strings **wagtail-localize** extracts, so its configuration applies
(`translatable_fields`, `SynchronizedField`): model fields like the title and search
description, StreamField blocks (by block id) and rich text, split into paragraphs with links
kept as placeholders (`<a id="a1">`). The slug isn't sent: it follows the translated title.
Strings that are already translated in wagtail-localize on a live translated page are imported
on the first push, so nothing is translated twice.

## How translations arrive

Each translation becomes a wagtail-localize string translation (machine, tool "Ponyglot"),
and the translated page gets a **draft revision** with all of them:

| The page in the target language | What happens |
|---|---|
| doesn't exist | created as a draft (its parent must exist in that language; otherwise the translations wait, and follow when the parent appears) |
| synced by wagtail-localize | a new draft revision; the live page doesn't change |
| an alias of the source page | becomes its own page; live it shows what it showed before, the translation is its draft |
| translated by hand, or its wagtail-localize sync was stopped | not written; the translations wait in **Ponyglot → Translation suggestions** |

A string an editor translated by hand in wagtail-localize is never overwritten; the new
translation waits as a suggestion (applying it there overwrites the string).

**Review and approve** in wagtail-localize's editor, as usual: editors change strings there and
publish. Publishing reports the approval to Ponyglot, with the editors' changes (they go into
the translation memory). Deleting the translated page rejects what was waiting in its draft.

**QA:** wagtail-localize's editor doesn't show Ponyglot's QA findings, so translations with QA
errors stay in Ponyglot's review queue (dashboard) until they're fixed or released there.

## Settings

```python
PONYGLOT = {
    ...,
    "WAGTAIL": {
        "USER": "ponyglot",  # the inactive user that authors the drafts
    },
}
```

## Not yet

- Snippets (translatable snippets work in wagtail-localize; the connector syncs pages only).
- "Machine translate" in wagtail-localize's editor through Ponyglot.

## Development

```sh
make install   # the core from ../ponyglot
make check     # ruff and the tests (SQLite)
```

BSD-3-Clause. Contact: hello@ponyglot.app
