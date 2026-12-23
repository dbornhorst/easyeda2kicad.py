clean: clean-build clean-pyc clean-test

clean-build:
	rm -fr build/
	rm -fr dist/
	rm -fr .eggs/
	find . -name '*.egg-info' -exec rm -fr {} +
	find . -name '*.egg' -exec rm -f {} +

clean-pyc:
	find . -name '*.pyc' -exec rm -f {} +
	find . -name '*.pyo' -exec rm -f {} +
	find . -name '*~' -exec rm -f {} +
	find . -name '__pycache__' -exec rm -fr {} +

clean-test:
	rm -fr .tox/
	rm -f .coverage
	rm -fr htmlcov/

dist: clean
	python setup.py bdist_wheel
	python setup.py sdist
	

# ---- Local install (fork workflow) ----
KICAD_PLUGIN_DIR ?= $(HOME)/Documents/KiCad/10.0/plugins
PLUGIN_ID := com.github.dbornhorst.easyeda2kicad

.PHONY: install install-kicad-plugin uninstall test

install:
	uv tool install --editable --python 3.12 --reinstall .

install-kicad-plugin:
	mkdir -p "$(KICAD_PLUGIN_DIR)"
	ln -sfn "$(CURDIR)/kicad_plugin" "$(KICAD_PLUGIN_DIR)/$(PLUGIN_ID)"
	@echo "Linked plugin. Restart KiCad to load it."

uninstall:
	-uv tool uninstall easyeda2kicad
	rm -f "$(KICAD_PLUGIN_DIR)/$(PLUGIN_ID)"

test:
	uv run --no-project --python 3.12 --with pytest --with-editable . pytest -q
