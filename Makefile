.PHONY: setup test reproduce-classifier

PYTHON ?= python3
VENV ?= .venv

setup:
	$(PYTHON) -m venv $(VENV)
	. $(VENV)/bin/activate && pip install --upgrade pip && pip install -r requirements.txt

test:
	. $(VENV)/bin/activate && pytest

reproduce-classifier:
	. $(VENV)/bin/activate && $(PYTHON) train_classifier_v2.py
