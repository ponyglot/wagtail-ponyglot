"""Wagtail connector for Ponyglot: translate pages through wagtail-localize with glossary,
translation memory and delta sync."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("wagtail-ponyglot")
except PackageNotFoundError:  # running from a source checkout without installing
    __version__ = "0.0.0"
