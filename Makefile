.PHONY: doctor status check check-repo tasks sources audit report readiness
.PHONY: test coverage quality quality-worktree quality-local quality-repo
.PHONY: quality-static quality-static-worktree
.PHONY: clean-generated

DEFAULT_PYTHON := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
PYTHON ?= $(DEFAULT_PYTHON)

doctor:
	"$(PYTHON)" scripts/harness.py doctor

status:
	"$(PYTHON)" scripts/harness.py status

check:
	"$(PYTHON)" scripts/harness.py check --profile local

check-repo:
	"$(PYTHON)" scripts/harness.py check --profile remote

tasks:
	"$(PYTHON)" scripts/harness.py task-list

sources:
	"$(PYTHON)" scripts/harness.py source-list

audit:
	"$(PYTHON)" scripts/harness.py source-audit

report:
	"$(PYTHON)" scripts/harness.py report

readiness:
	"$(PYTHON)" scripts/harness.py git-readiness

test:
	"$(PYTHON)" -m unittest discover -s tests -v

coverage:
	"$(PYTHON)" -m coverage erase
	@status=0; combine_status=0; report_status=0; \
		PYTHONPATH=scripts "$(PYTHON)" -m coverage run -m unittest discover -s tests || status=$$?; \
		"$(PYTHON)" -m coverage combine || combine_status=$$?; \
		"$(PYTHON)" -m coverage report || report_status=$$?; \
		if [ $$status -ne 0 ]; then exit $$status; fi; \
		if [ $$combine_status -ne 0 ]; then exit $$combine_status; fi; \
		exit $$report_status

quality: quality-local

quality-worktree: report
	$(MAKE) check
	$(MAKE) coverage
	$(MAKE) quality-static-worktree

quality-local: quality-worktree
	"$(PYTHON)" scripts/harness.py git-readiness

quality-repo: report
	$(MAKE) check-repo
	$(MAKE) coverage
	$(MAKE) quality-static-worktree
	"$(PYTHON)" scripts/harness.py git-readiness

quality-static: quality-static-worktree
	"$(PYTHON)" scripts/harness.py git-readiness

quality-static-worktree:
	"$(PYTHON)" -m compileall -q scripts
	sh -n init.sh
	git diff --check

clean-generated:
	rm -f .coverage .coverage.* docs/generated/status.md
	rm -rf .hypothesis
	find scripts tests -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
	find scripts tests -type d -name '__pycache__' -empty -delete
