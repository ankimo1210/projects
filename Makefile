# Workspace-wide convenience targets.
#
# Most Python work runs inside a single uv workspace at the repo root
# (see pyproject.toml [tool.uv.workspace] for the canonical member list).
#
# `johnhull/hullkit` is a workspace member (used by johnhull notebooks).
# `aisan_lbo_case/` uses requirements.txt; `csharp_calc/` is .NET;
# `notebooks/` has no managed env.

.PHONY: health-web-check help install sync lint fmt fmt-fix test test-extra clean tree report books sde-check hull-report hull-book hull-artifacts-check hull-notebooks-check hull-core-notebooks-check hull-paper-corpus-check hull-paper-corpus-gold-check hull-paper-corpus-v2-check hull-release-check hull-release rough-vol optimal-execution

help:
	@echo "Workspace targets (run from repo root):"
	@echo "  make install  - uv sync --all-packages (creates root .venv)"
	@echo "  make sync     - alias for install"
	@echo "  make lint     - uv run ruff check ."
	@echo "  make fmt      - uv run ruff format --check ."
	@echo "  make fmt-fix  - uv run ruff format ."
	@echo "  make test     - uv run pytest"
	@echo "  make test-extra - Python suites outside the workspace (WSET, aisan, email demo, komorebi, tokyo subway)"
	@echo "  make clean    - remove pyc / __pycache__ / .pytest_cache / .ruff_cache"
	@echo "  make tree     - print a project tree (depth 2, ignoring heavy dirs)"
	@echo "  make report   - build the offline analytics portal (analytics/report/site/)"
	@echo "  make books    - build the analytics Jupyter Books"
	@echo "  make sde-check - typecheck, lint, build, and test the interactive SDE book"
	@echo "  make health-web-check - typecheck, lint, test, and build health/web (npm ci once)"
	@echo "  make hull-report - build the offline johnhull portal (johnhull/report/site/)"
	@echo "  make hull-book   - build the johnhull Jupyter Book (johnhull/book/_build/)"
	@echo "  make hull-artifacts-check - rebuild vol 19-28 in /tmp and compare references"
	@echo "  make hull-notebooks-check - fresh-execute vol 18-28 in /tmp"
	@echo "  make hull-core-notebooks-check - fresh-execute vol 01-17 + the 2 legacy notebooks"
	@echo "  make hull-paper-corpus-check - verify PDF sources, page profiles, and corpus tests"
	@echo "  make hull-paper-corpus-gold-check - verify selected pages and reviewed assertions"
	@echo "  make hull-paper-corpus-v2-check - verify v2 schemas, conversion, and determinism"
	@echo "  make hull-release-check - verify the johnhull A5-A8 release candidate contract"
	@echo "    add HULL_RELEASE_FLAGS=--require-tracked after committing release files"
	@echo "  make hull-release - fresh project tests/lint/notebooks/report/book/release gate"
	@echo "  make rough-vol   - rough_volatility quick demo (experiments + report + notebook)"
	@echo "  make optimal-execution - optimal_execution quick end-to-end visual lab"
	@echo ""
	@echo "Workspace members: see pyproject.toml [tool.uv.workspace]"
	@echo ""
	@echo "Outside the workspace:"
	@echo "  notebooks, kaggle, shortest_path, cpp_algo_lab (manual envs)"

install sync:
	uv sync --all-packages

lint:
	uv run --no-sync ruff check .

fmt:
	uv run --no-sync ruff format --check .

fmt-fix:
	uv run --no-sync ruff format .

# Single-threaded BLAS/OpenMP: the johnhull research studies refuse to run
# otherwise (determinism), and their own READMEs run them this way.
test:
	OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 uv run --no-sync pytest
	@if command -v npm >/dev/null 2>&1; then \
		$(MAKE) --no-print-directory sde-check; \
	else \
		echo "SKIP sde-check: npm is not on PATH"; \
	fi

# Python test suites that are not uv workspace members, so `make test` never
# runs them. Each uses the runner its own README documents; the WSET corpus has
# its own uv project and lock (uv creates its .venv on first run).
PY := $(CURDIR)/.venv/bin/python
test-extra:
	cd WSET && $(MAKE) --no-print-directory test-python PYTHON=$(PY)
	cd WSET/wset_l3_question_corpus && env -u VIRTUAL_ENV uv run --extra dev pytest -q
	cd coding-eval && env -u VIRTUAL_ENV uv run --extra dev pytest -q
	cd aisan_lbo_case && $(PY) -m pytest tests -q
	cd interactive-email-demo && $(PY) -m unittest discover -s tests
	$(PY) -m unittest discover -s komorebi-3d/tests
	cd tokyo_subway_3d && PYTHONPATH=src $(PY) -m pytest tests -q

report:
	cd analytics/report && PYTHONPATH=. uv run --no-sync python -m analytics_portal.build
	@echo "Open analytics/report/site/index.html in a browser (works offline)."

books:
	uv run --no-sync jupyter-book build analytics/linear_algebra/book/
	uv run --no-sync jupyter-book build analytics/neural_net/book/
	uv run --no-sync jupyter-book build analytics/bayesian/book/
	uv run --no-sync jupyter-book build analytics/laplace/book/
	uv run --no-sync jupyter-book build analytics/fourier/book/
	uv run --no-sync jupyter-book build analytics/differential_equation/ode-book/book/
	uv run --no-sync jupyter-book build analytics/differential_equation/pde-book/book/
	uv run --no-sync jupyter-book build analytics/machine_learning/book/
	uv run --no-sync jupyter-book build analytics/statistics/book/
	uv run --no-sync jupyter-book build analytics/quant_research/book/

sde-check:
	npm --prefix analytics/differential_equation/sde-book run typecheck
	npm --prefix analytics/differential_equation/sde-book run lint
	npm --prefix analytics/differential_equation/sde-book test

hull-report:
	PYTHONPATH=johnhull/hullkit/src:johnhull/report uv run --no-sync python -m report_builder.build
	PYTHONPATH=johnhull/hullkit/src uv run --no-sync python johnhull/scripts/build_chapter01_portal.py
	uv run --no-sync python johnhull/scripts/fast_acceptance.py build
	uv run --no-sync python johnhull/scripts/fast_acceptance_options.py build
	uv run --no-sync python johnhull/scripts/fast_acceptance_advanced_options.py build
	uv run --no-sync python johnhull/scripts/fast_acceptance_risk_credit.py build
	uv run --no-sync python johnhull/scripts/fast_acceptance_final.py build
	@echo "Open johnhull/report/site/index.html in a browser (works offline)."

hull-book:
	uv run --no-sync jupyter-book build johnhull/book/

hull-notebooks-check:
	uv run --no-sync --package hullkit python johnhull/scripts/verify_frontier_notebooks.py

hull-artifacts-check:
	uv run --no-sync --package hullkit python johnhull/scripts/verify_frontier_artifacts.py

hull-core-notebooks-check:
	uv run --no-sync --package hullkit python johnhull/scripts/verify_core_notebooks.py

hull-paper-corpus-check:
	uv run --no-sync python johnhull/scripts/build_paper_corpus_release.py --check --corpus-root johnhull/references/processed
	uv run --no-sync pytest -q -s johnhull/tests/paper_corpus

hull-paper-corpus-gold-check:
	uv run --no-sync python johnhull/scripts/build_paper_gold.py --check
	uv run --no-sync python johnhull/scripts/import_paper_gold_layout.py --check
	uv run --no-sync python johnhull/scripts/build_extractor_benchmark.py --check
	uv run --no-sync python johnhull/scripts/build_paper_table_gold.py --check
	uv run --no-sync python johnhull/scripts/build_paper_formula_gold.py --check
	uv run --no-sync python johnhull/scripts/build_paper_semantics.py --check
	uv run --no-sync python johnhull/scripts/build_paper_retrieval.py --check
	uv run --no-sync python johnhull/scripts/build_paper_implementation_gold.py --check
	uv run --no-sync pytest -q -s johnhull/tests/paper_corpus/test_gold.py

hull-paper-corpus-v2-check: hull-paper-corpus-gold-check
	uv run --no-sync python johnhull/scripts/build_paper_corpus_release.py --check --corpus-root johnhull/references/processed
	uv run --no-sync pytest -q -s johnhull/tests/paper_corpus/test_mineru.py johnhull/tests/paper_corpus/test_semantic.py johnhull/tests/paper_corpus/test_release.py

hull-release-check:
	PYTHONPATH=johnhull/report uv run --no-sync --package hullkit python johnhull/scripts/verify_release.py $(HULL_RELEASE_FLAGS)

hull-release:
	uv run --no-sync --package deep-hedge-price pytest -s -q deep_hedge_price/tests
	uv run --no-sync --package hullkit pytest -s -q johnhull/hullkit/tests johnhull/report/tests
	uv run --no-sync ruff check deep_hedge_price/src deep_hedge_price/tests deep_hedge_price/scripts deep_hedge_price/notebooks/02_neural_pricing_surrogate.ipynb johnhull/hullkit/src johnhull/hullkit/tests johnhull/scripts johnhull/report/report_builder johnhull/report/tests
	uv run --no-sync ruff format --check deep_hedge_price/src deep_hedge_price/tests deep_hedge_price/scripts deep_hedge_price/notebooks/02_neural_pricing_surrogate.ipynb johnhull/hullkit/src johnhull/hullkit/tests johnhull/scripts johnhull/report/report_builder johnhull/report/tests
	$(MAKE) hull-artifacts-check
	$(MAKE) hull-notebooks-check
	$(MAKE) hull-core-notebooks-check
	$(MAKE) hull-paper-corpus-v2-check
	$(MAKE) hull-report
	$(MAKE) hull-book
	$(MAKE) hull-release-check

rough-vol:
	cd rough_volatility && $(MAKE) demo

optimal-execution:
	cd optimal_execution && $(MAKE) demo

clean:
	@find . -type d \( -name __pycache__ -o -name .pytest_cache -o -name .ruff_cache -o -name .mypy_cache \) \
	  -not -path './.git/*' -not -path '*/.venv/*' -not -path '*/node_modules/*' \
	  -prune -exec rm -rf {} + 2>/dev/null || true
	@find . -name '*.pyc' -not -path './.git/*' -not -path '*/.venv/*' -delete 2>/dev/null || true
	@echo "cleaned."

tree:
	@command -v tree >/dev/null 2>&1 && \
	  tree -L 2 -a -I '.git|.venv|venv|node_modules|__pycache__|_data|_logs|_archive|target|dist|build|.next' || \
	  find . -maxdepth 2 -not -path './.git*' -not -path '*/.venv*' -not -path '*/node_modules*' -not -path './_data*' -not -path './_logs*' -not -path './_archive*' | sort

# Local Health UI: requires npm ci in health/web once.
health-web-check:
	cd health/web && npm run typecheck && npm run lint && npm test && npm run build
