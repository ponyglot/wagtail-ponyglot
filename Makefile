.PHONY: help install check lint format test matrix test-versions dist coverage

help:  ## Show targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-18s %s\n", $$1, $$2}'

install:  ## Install with development dependencies (the core from ../ponyglot)
	uv sync

check: lint test  ## Everything CI would run

lint:  ## Ruff lint + format check
	uv run ruff check .
	uv run ruff format --check .

format:  ## Apply ruff fixes and formatting
	uv run ruff check --fix .
	uv run ruff format .

test:  ## Run the tests (SQLite, no services needed)
	uv run pytest

coverage:  ## Run the tests with coverage (terminal report and coverage.xml)
	uv run pytest --cov --cov-report=term-missing:skip-covered --cov-report=xml

# Supported combinations: Wagtail 7.0 LTS with Django 5.2 (Python 3.10–3.13), Wagtail 8 with
# Django 5.2, 6.0 and 6.1 (6.1 on Python 3.12–3.15; oldest and newest Python of each). Each runs in a throwaway environment,
# not the lockfile's; the core comes from CORE (default: the checkout next to this repository).
MATRIX := 3.10:5.2:7.0 3.13:5.2:7.0 3.12:5.2:8.0 3.12:6.0:8.0 3.14:6.0:8.0 3.12:6.1:8.0 3.15:6.1:8.0
# wagtail-localize 1.14 needs Wagtail 8.
LOCALIZE_7.0 := <1.14
CORE ?= ../ponyglot

matrix:  ## Run the tests on every supported Python × Django × Wagtail combination
	@set -e; for combo in $(MATRIX); do \
		py=$${combo%%:*}; rest=$${combo#*:}; \
		$(MAKE) --no-print-directory test-versions PY=$$py DJANGO=$${rest%%:*} WAGTAIL=$${rest#*:}; \
	done

test-versions:  ## One combination: make test-versions PY=3.10 DJANGO=5.2 WAGTAIL=7.0
	@echo "--- Python $(PY), Django $(DJANGO), Wagtail $(WAGTAIL)"
	uv run --no-project --isolated --python $(PY) --with-editable . --with-editable $(CORE) \
		--with "django==$(DJANGO).*" --with "wagtail==$(WAGTAIL).*" --with "wagtail-localize$(LOCALIZE_$(WAGTAIL))" \
		--with pytest --with pytest-django \
		python -m pytest -q -p no:cacheprovider

dist:  ## Build the release into dist/ and check it (metadata, README rendering, install)
	rm -rf dist
	uv build
	uvx twine check --strict dist/*
	uv run --no-project --isolated --with dist/*.whl --with-editable $(CORE) \
		python -c "import wagtail_ponyglot; print('wagtail-ponyglot', wagtail_ponyglot.__version__)"
