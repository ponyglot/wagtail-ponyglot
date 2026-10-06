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
