from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class WagtailPonyglotConfig(AppConfig):
    name = "wagtail_ponyglot"
    verbose_name = _("Ponyglot: Wagtail")
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from django.db.models.signals import post_delete, post_save
        from ponyglot.adapters import registry
        from wagtail import signals as wagtail_signals

        from . import checks  # noqa: F401 (registers system checks)
        from .adapter import WagtailAdapter
        from .signals import deleted, published, saved, unpublished

        registry.register(WagtailAdapter())
        for signal, receiver, uid in (
            (wagtail_signals.page_published, published, "page_published"),
            (wagtail_signals.page_unpublished, unpublished, "page_unpublished"),
            (wagtail_signals.published, published, "published"),
            (wagtail_signals.unpublished, unpublished, "unpublished"),
            (post_save, saved, "saved"),
            (post_delete, deleted, "deleted"),
        ):
            signal.connect(receiver, dispatch_uid=f"wagtail_ponyglot.{uid}")
