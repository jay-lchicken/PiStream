PYTHON ?= .venv/bin/python

.PHONY: dev backend frontend build test package

dev: backend

backend:
	PISTREAM_DEMO=1 PYTHONPATH=backend $(PYTHON) -m pistream --port 8080

frontend:
	npm --prefix frontend run dev

build:
	npm --prefix frontend run build

test:
	PYTHONPATH=backend $(PYTHON) -m pytest -q backend/tests
	npm --prefix frontend test

package: build
	./packaging/build-deb.sh
