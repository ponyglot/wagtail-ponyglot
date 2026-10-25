# Changelog

## Unreleased (0.1.0)

First release: Ponyglot for Wagtail pages, through wagtail-localize. Depends on `ponyglot`.

- Units: live source-language pages (`wagtail:page:<translation_key>`); segments are the
  strings wagtail-localize extracts (fields, StreamField blocks, rich text paragraphs), with
  keys from their content paths that stay stable when the text changes. Slugs follow the
  translated title. Existing wagtail-localize translations of live pages are imported on the
  first push.
- Delivery: string translations in wagtail-localize (machine, "Ponyglot") and a draft revision
  of the translated page; new pages as drafts under an already translated parent (waiting
  pages follow once it exists); aliases become their own pages without changing what's live;
  hand-translated pages and strings are never overwritten (the translations wait as
  suggestions).
- Approval: publishing the translated page reports the translations as approved, with
  editors' changes; deleting it rejects them. Publishing, unpublishing or deleting a source
  page updates the unit with the next sync.
- System checks: wagtail-localize installed, Wagtail i18n enabled.
- Translatable snippets (`wagtail:snippet:<app_label.model>:<translation_key>`): with draft
  states like pages; without them, strings only, approved when an editor saves the
  translation. `WAGTAIL["SNIPPETS"]` limits them.
- *Ponyglot translations* in the Wagtail admin (page header, page and snippet listings): the
  state per language from the cloud, translate (with cost confirmation), fetch, review the
  draft; fetches first when no sync ran within `WAGTAIL["FETCH_AFTER_MINUTES"]`.
- **Translation dashboard** in the Wagtail admin (sidebar: *Translations*, permission
  `ponyglot.use_dashboard`, also in Wagtail's group editor): the site per language,
  site-wide translate and sync, the documents that need attention with filters and a bulk
  translate; a summary panel on the admin's home page (cached for 5 minutes).
- wagtail-localize's **Machine translate** answered from Ponyglot's delivered translations
  (`PonyglotMachineTranslator`): no engine call, nothing billed.
- **Publish right away** on request (cloud ADR 0022): a checkbox on the Ponyglot view and the
  dashboard's documents; the draft revision is published in the requesting editor's name when
  the translation arrives, unless QA found an error, the draft has other changes, the editor
  may not publish or the parent page isn't live in that language.
- Tested on Wagtail 7.0 LTS (Django 5.2) and Wagtail 8 (Django 5.2, 6.0, 6.1): `make matrix`.
