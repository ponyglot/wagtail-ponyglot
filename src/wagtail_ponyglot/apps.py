from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class WagtailPonyglotConfig(AppConfig):
    name = "wagtail_ponyglot"
    verbose_name = _("Ponyglot: Wagtail")
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from django.db.models.signals import post_delete
        from ponyglot.adapters import registry
        from wagtail.signals import page_published, page_unpublished

        from . import checks  # noqa: F401 (registers system checks)
        from .adapter import WagtailAdapter
        from .signals import page_deleted, published, unpublished

        registry.register(WagtailAdapter())
        page_published.connect(published, dispatch_uid="wagtail_ponyglot.published")
        page_unpublished.connect(unpublished, dispatch_uid="wagtail_ponyglot.unpublished")
        post_delete.connect(page_deleted, dispatch_uid="wagtail_ponyglot.page_deleted")
