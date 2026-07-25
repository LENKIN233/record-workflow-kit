.PHONY: doctor status check check-repo tasks sources audit report readiness
.PHONY: test coverage quality quality-local quality-repo quality-static
.PHONY: clean-generated

PYTHON ?= python3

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
	PYTHONPATH=scripts "$(PYTHON)" -m coverage run -m unittest discover -s tests -v
	"$(PYTHON)" -m coverage combine
	"$(PYTHON)" -m coverage report

quality: quality-local

quality-local: report check coverage quality-static

quality-repo: report check-repo coverage quality-static

quality-static:
	"$(PYTHON)" -m compileall -q scripts
	sh -n init.sh
	git diff --check
	"$(PYTHON)" scripts/harness.py git-readiness

clean-generated:
	rm -f .coverage docs/generated/status.md
	rm -rf .hypothesis
	find scripts tests -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
	find scripts tests -type d -name '__pycache__' -empty -delete
