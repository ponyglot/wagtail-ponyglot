"""The Ponyglot view of a page or snippet in the Wagtail admin.

Reached from the page header's and listings' "Ponyglot translations" button. It shows the
translation state per language (from the cloud, short timeout; a failure shows a message) and
the next step: **Translate** (request a translation of what's missing or changed), **Review**
(the translated draft in wagtail-localize's editor), or nothing. If no sync round ran lately,
opening it fetches this object's translations first.
"""

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from ponyglot import publishing, sync
from ponyglot.adapters import registry
from ponyglot.client import APIError, Client, ConfigurationError
from ponyglot.conf import get_config
from ponyglot.models import Suggestion, SuggestionStatus, SyncState

from . import conf
from .adapter import is_page, locale_for

ACTIVE_JOB = ("queued", "running")


def _adapter():
    return registry.get("wagtail")


def _client():
    return Client(timeout=10, retries=0)


def can_edit(user, obj):
    if is_page(obj):
        return obj.permissions_for_user(user).can_edit()
    meta = obj._meta
    return user.has_perm(f"{meta.app_label}.change_{meta.model_name}")


def _object(request, key):
    obj = _adapter().get_object(key)
    if obj is None:
        raise Http404
    if not can_edit(request.user, obj):
        raise PermissionDenied
    return obj


def status_url(obj):
    return reverse("wagtail_ponyglot:status", args=[_adapter().external_key(obj)])


def _overdue(run):
    return run is None or timezone.now() - run.finished_at > conf.fetch_after()


def _languages(obj, key, cloud_status, jobs):
    """Per target language: what the cloud reports (missing or stale, in review, held by QA)
    and what waits on the site (translations to review in a draft, or not written)."""
    names = dict(settings.LANGUAGES)
    segments = (cloud_status or {}).get("segments", [])
    attention_urls = {
        lang["code"]: lang.get("attention_url", "")
        for lang in (cloud_status or {}).get("languages", [])
    }
    running = [job for job in jobs if job.get("status") in ACTIVE_JOB]
    source = get_config().source_language
    result = []
    for code in get_config().languages:
        if code == source:
            continue
        states = [segment["states"].get(code, "missing") for segment in segments]
        held = sum(
            1
            for segment in segments
            if code in segment.get("held_back", []) or segment["states"].get(code) == "attention"
        )
        locale = locale_for(code)
        target = obj.get_translation_or_none(locale) if locale else None
        suggestions = Suggestion.objects.filter(external_key=key, language=code)
        drafted = suggestions.filter(status=SuggestionStatus.DRAFTED).count()
        language = {
            "code": code,
            "name": names.get(code, code),
            "no_locale": locale is None,
            "untranslated": sum(1 for s in states if s in ("missing", "stale")),
            "in_review": sum(1 for s in states if s == "review"),
            "held": held,
            "attention_url": attention_urls.get(code, ""),
            "waiting": suggestions.filter(status=SuggestionStatus.PENDING).count(),
            "drafted": drafted,
            "review_url": _adapter().edit_url(target) if target is not None and drafted else "",
            "translating": any(
                job.get("languages") is None or code in job["languages"] for job in running
            ),
        }
        language["done"] = bool(cloud_status) and not (
            language["untranslated"]
            or language["in_review"]
            or language["held"]
            or language["waiting"]
            or drafted
        )
        result.append(language)
    return result


def overview(obj, *, refresh=False):
    adapter = _adapter()
    key = adapter.external_key(obj)
    cloud_status, cloud_error, jobs, ready, fetched = None, "", [], 0, None
    try:
        client = _client()
        if refresh and _overdue(sync.last_fetch(key)):
            fetched = sync.refresh(client, key)
        cloud_status = client.unit_status(key)
        jobs = [job for job in client.jobs() if job.get("units") is None or key in job["units"]][:5]
        ready = sum(1 for result in client.results(unit=key) if result["unit"] == key)
    except (APIError, ConfigurationError) as error:
        if getattr(error, "status", None) == 404:
            cloud_error = _("This content hasn't been synced yet.")
        else:
            cloud_error = str(error)
    languages = _languages(obj, key, cloud_status, jobs)
    unpushed = SyncState.objects.filter(external_key=key, dirty=True).exists()
    untranslated = [lang["code"] for lang in languages if lang["untranslated"]]
    return {
        "object": obj,
        "key": key,
        "edit_url": adapter.edit_url(obj),
        "cloud_status": cloud_status,
        "cloud_error": cloud_error,
        "languages": languages,
        "jobs": jobs,
        "ready": ready,
        "fetched": fetched,
        "translating": any(job.get("status") in ACTIVE_JOB for job in jobs),
        "untranslated": untranslated,
        "translate_due": bool(untranslated) or unpushed or cloud_status is None,
        "last_fetch": sync.last_fetch(key),
    }


def status(request, key):
    obj = _object(request, key)
    context = overview(obj, refresh=True)
    context["title"] = _("Translations of “%s”") % obj
    context["publish"] = publishing.choice(request.user, _adapter(), obj)
    return render(request, "wagtail_ponyglot/status.html", context)


def _back(obj):
    return redirect(status_url(obj))


def translate(request, key):
    obj = _object(request, key)
    if request.method != "POST":
        return _back(obj)
    languages = request.POST.getlist("languages")
    publish = publishing.requested(request) and _adapter().can_publish(request.user, obj)
    try:
        client = _client()
        sync.push(client, sync.Report(), keys=[key])  # what the editor sees is what's sent
        payload = {"type": "translate", "units": [key]}
        if languages:
            payload["languages"] = languages
        if request.POST.get("confirm"):
            payload["confirm"] = True
        if publish:
            payload.update(publishing.job_options(request))
        job = client.create_job(**payload)
    except APIError as error:
        if error.code == "confirmation_required":
            return render(
                request,
                "wagtail_ponyglot/confirm.html",
                {
                    "object": obj,
                    "key": key,
                    "estimate": error.data.get("estimate", {}),
                    "languages": languages,
                    "publish_requested": publish,
                    "title": _("Confirm translation"),
                },
            )
        messages.error(request, _("Ponyglot: %s") % error)
        return _back(obj)
    except ConfigurationError as error:
        messages.error(request, str(error))
        return _back(obj)
    if publish:
        message = _(
            "Translation requested (%(segments)s texts). When it's done, “Fetch translations "
            "now” brings it in and publishes it as you (or wait for the next scheduled sync)."
        )
    else:
        message = _(
            "Translation requested (%(segments)s texts). When it's done, “Fetch translations "
            "now” brings it into your drafts (or wait for the next scheduled sync)."
        )
    messages.success(request, message % {"segments": job.get("estimated_segments", 0)})
    return _back(obj)


def fetch(request, key):
    """Fetch this object's finished translations (and push it if it changed)."""
    obj = _object(request, key)
    if request.method == "POST":
        try:
            report = sync.refresh(_client(), key)
        except (APIError, ConfigurationError) as error:
            messages.error(request, _("Ponyglot: %s") % error)
        else:
            messages.success(
                request,
                ngettext(
                    "%(n)s translation received.", "%(n)s translations received.", report.delivered
                )
                % {"n": report.delivered},
            )
    return _back(obj)
