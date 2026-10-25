# wagtail-ponyglot

[![PyPI](https://img.shields.io/pypi/v/wagtail-ponyglot)](https://pypi.org/project/wagtail-ponyglot/)
[![Coverage](https://codecov.io/gh/ponyglot/wagtail-ponyglot/branch/main/graph/badge.svg)](https://codecov.io/gh/ponyglot/wagtail-ponyglot)
[![Python versions](https://img.shields.io/pypi/pyversions/wagtail-ponyglot)](https://pypi.org/project/wagtail-ponyglot/)
[![Django versions](https://img.shields.io/pypi/frameworkversions/django/wagtail-ponyglot)](https://www.djangoproject.com/)
[![Wagtail versions](https://img.shields.io/pypi/frameworkversions/wagtail/wagtail-ponyglot)](https://wagtail.org/)

Wagtail connector for Ponyglot: translate pages and snippets through **wagtail-localize** with
glossary, translation memory and delta sync. Translations arrive as **drafts** in wagtail-localize's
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

Every **live page in the source language**, and every **translatable snippet**
(`TranslatableMixin`) registered with Wagtail. Wagtail keeps one object per locale, linked by
`translation_key`; a unit is `wagtail:page:<translation_key>` or
`wagtail:snippet:<app_label.model>:<translation_key>`. Drafts aren't sent: publishing a source
page or snippet sends its new content with the next sync (saving, for snippets without draft
states). Limit the snippets with `WAGTAIL["SNIPPETS"]`.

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

Snippets with draft states (`DraftStateMixin`) work like pages, without parents or aliases.
Snippets **without** draft states would go live on saving: Ponyglot writes their strings into
translations wagtail-localize already synchronises, and an editor saves them in its editor
(that's the approval). A snippet that isn't translated yet isn't created: translate it in
wagtail-localize first (*Translate*), and the waiting translations follow.

A string an editor translated by hand in wagtail-localize is never overwritten; the new
translation waits as a suggestion (applying it there overwrites the string).

**In the Wagtail admin**, *Ponyglot translations* (page header, page and snippet listings)
shows an object's state per language from the cloud: texts missing or changed, on their way,
held by QA, in a draft or waiting. **Translate what's missing or changed** requests a
translation (large ones ask for confirmation), **Fetch translations now** brings finished ones
in, and **Review and publish** opens the translated draft. If no sync ran lately, opening the
view fetches the object's translations first.

**The translation dashboard** (sidebar: *Translations*) covers the whole site: per language,
texts missing or changed, held by QA or waiting; **Translate everything missing or changed**
and **Sync now**; and the documents that need attention (filtered by content type and
language), each linking to its *Ponyglot translations* view, with a bulk **Translate the
selected documents**. The admin's home page shows a short summary per language (cached for 5
minutes). Both need the permission *Can use the translation dashboard* (superusers have it;
for groups: *Settings → Groups → Other permissions*). It's the Django admin's *Ponyglot ›
Translation dashboard*, for sites that use Wagtail's admin only.

**Review and approve** in wagtail-localize's editor, as usual: editors change strings there and
publish. Publishing reports the approval to Ponyglot, with the editors' changes (they go into
the translation memory). Deleting the translated page rejects what was waiting in its draft.

**QA:** wagtail-localize's editor doesn't show Ponyglot's QA findings, so translations with QA
errors stay in Ponyglot's review queue (dashboard) until they're fixed or released there.

## Publish right away

On the Ponyglot view of a page or snippet, and for documents selected on the dashboard,
editors who may publish (`can_publish()` for pages, `publish_<model>` for snippets) can tick
**Publish the translation right away** (`PONYGLOT["PUBLISH_BY_DEFAULT"]` pre-ticks it). The
draft revision is then published in their name when the translation arrives (Wagtail's log
shows them), if no QA error was found, the draft has no editor's changes or other translations
waiting, and the parent page is live in that language. Snippets without draft states keep
their flow. Otherwise the draft waits for review, and the sync report says why.

## "Machine translate" in wagtail-localize

```python
WAGTAILLOCALIZE_MACHINE_TRANSLATOR = {
    "CLASS": "wagtail_ponyglot.machine_translator.PonyglotMachineTranslator",
}
```

wagtail-localize's **Machine translate** button then fills empty strings from the translations
Ponyglot already delivered to this site for the same source text (approved ones with editors'
corrections first; rejected ones never). Nothing is sent to an engine or billed. Strings
Ponyglot hasn't translated stay empty: request them with *Ponyglot translations*.

## Settings

```python
PONYGLOT = {
    ...,
    "WAGTAIL": {
        "USER": "ponyglot",  # the inactive user that authors the drafts
        "SNIPPETS": ["home.footer"],  # translatable snippet models to sync; default: all
        "FETCH_AFTER_MINUTES": 15,  # the admin view fetches translations if none came since
    },
}
```

## Development

```sh
make install   # the core from ../ponyglot
make check     # ruff and the tests (SQLite)
make matrix    # every supported Python × Django × Wagtail combination
```

Supported: Wagtail 7.0 LTS with Django 5.2, Wagtail 8 with Django 5.2, 6.0 and 6.1.

BSD-3-Clause. Contact: hello@ponyglot.app
