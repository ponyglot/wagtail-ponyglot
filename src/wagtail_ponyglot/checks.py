from django.apps import apps
from django.conf import settings
from django.core.checks import Error, Warning, register


@register()
def wagtail_localize_installed(app_configs, **kwargs):
    """Translations are written through wagtail-localize: without it there's nowhere to put
    them. Wagtail's i18n must be on, too."""
    problems = []
    if not apps.is_installed("wagtail_localize"):
        problems.append(
            Error(
                "wagtail_ponyglot needs wagtail-localize.",
                hint='Add "wagtail_localize" and "wagtail_localize.locales" to INSTALLED_APPS.',
                id="wagtail_ponyglot.E001",
            )
        )
    if not getattr(settings, "WAGTAIL_I18N_ENABLED", False):
        problems.append(
            Warning(
                "WAGTAIL_I18N_ENABLED is off: Wagtail keeps no pages per language.",
                hint="Set WAGTAIL_I18N_ENABLED = True and WAGTAIL_CONTENT_LANGUAGES.",
                id="wagtail_ponyglot.W001",
            )
        )
    return problems
