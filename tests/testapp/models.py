from django.contrib.contenttypes.fields import GenericRelation
from django.db import models
from wagtail import blocks
from wagtail.fields import RichTextField, StreamField
from wagtail.models import DraftStateMixin, Page, RevisionMixin, TranslatableMixin
from wagtail.snippets.models import register_snippet


class ArticlePage(Page):
    intro = RichTextField(blank=True)
    body = StreamField(
        [
            ("heading", blocks.CharBlock()),
            ("paragraph", blocks.RichTextBlock()),
        ],
        blank=True,
    )

    content_panels = [*Page.content_panels, "intro", "body"]


@register_snippet
class Footer(TranslatableMixin, DraftStateMixin, RevisionMixin, models.Model):
    """A snippet with draft states: translations arrive as draft revisions."""

    text = models.CharField(max_length=255)
    _revisions = GenericRelation("wagtailcore.Revision", related_query_name="footer")

    class Meta(TranslatableMixin.Meta):
        pass

    def __str__(self):
        return self.text

    @property
    def revisions(self):
        return self._revisions


@register_snippet
class Category(TranslatableMixin, models.Model):
    """A snippet without draft states: saving publishes."""

    name = models.CharField(max_length=100)

    class Meta(TranslatableMixin.Meta):
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name
