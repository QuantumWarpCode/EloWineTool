PYTHON ?= python3
PREFIX ?= $(HOME)/.local
XDG_DATA_HOME ?= $(PREFIX)/share
APPLICATIONS_DIR ?= $(XDG_DATA_HOME)/applications
ICONS_DIR ?= $(XDG_DATA_HOME)/icons/hicolor/scalable/apps
BIN_DIR ?= $(PREFIX)/bin

.PHONY: install uninstall desktop icons test doctor gui clean

install: desktop icons
	pipx install --system-site-packages --force $(CURDIR)
	$(BIN_DIR)/ewt doctor

uninstall:
	pipx uninstall elowinetool || true
	pipx uninstall elowiinetool || true
	rm -f $(APPLICATIONS_DIR)/elowinetool.desktop
	rm -f $(APPLICATIONS_DIR)/elowiinetool.desktop
	rm -f $(ICONS_DIR)/elowinetool.svg

desktop:
	mkdir -p $(APPLICATIONS_DIR)
	install -m 0644 share/applications/elowinetool.desktop $(APPLICATIONS_DIR)/
	-update-desktop-database $(APPLICATIONS_DIR)

icons:
	mkdir -p $(ICONS_DIR)
	install -m 0644 share/icons/hicolor/scalable/apps/elowinetool.svg $(ICONS_DIR)/

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

doctor:
	PYTHONPATH=src $(PYTHON) -m elowinetool.cli doctor

gui:
	PYTHONPATH=src $(PYTHON) -m elowinetool.cli gui

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	find . -type d -name '*.egg-info' -prune -exec rm -rf {} +
	rm -rf .pytest_cache build dist
