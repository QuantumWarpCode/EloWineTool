PYTHON ?= python3
PREFIX ?= $(HOME)/.local
XDG_DATA_HOME ?= $(PREFIX)/share
APPLICATIONS_DIR ?= $(XDG_DATA_HOME)/applications
ICON_THEME_DIR ?= $(XDG_DATA_HOME)/icons/hicolor
ICONS_DIR ?= $(ICON_THEME_DIR)/scalable/apps
BIN_DIR ?= $(PREFIX)/bin
PIPX_BIN_DIR ?= $(shell pipx environment --value PIPX_BIN_DIR 2>/dev/null || printf '%s' "$(BIN_DIR)")

.PHONY: install uninstall desktop icons test doctor gui clean

install: desktop icons
	pipx install --system-site-packages --force $(CURDIR)
	$(PIPX_BIN_DIR)/ewt doctor

uninstall:
	pipx uninstall elowinetool || true
	pipx uninstall elowiinetool || true
	rm -f $(APPLICATIONS_DIR)/elowinetool.desktop
	rm -f $(APPLICATIONS_DIR)/elowiinetool.desktop
	rm -f $(ICONS_DIR)/elowinetool.svg
	rm -f $(ICONS_DIR)/elowiinetool.svg

desktop:
	mkdir -p $(APPLICATIONS_DIR)
	$(PYTHON) -c 'from pathlib import Path; import sys; text = Path("share/applications/elowinetool.desktop").read_text(); text = text.replace("Exec=ewt gui", "Exec=" + sys.argv[1] + "/ewt gui").replace("TryExec=ewt", "TryExec=" + sys.argv[1] + "/ewt"); Path(sys.argv[2]).write_text(text)' "$(PIPX_BIN_DIR)" "$(APPLICATIONS_DIR)/elowinetool.desktop"
	chmod 0644 $(APPLICATIONS_DIR)/elowinetool.desktop
	-update-desktop-database $(APPLICATIONS_DIR)

icons:
	mkdir -p $(ICONS_DIR)
	install -m 0644 share/icons/hicolor/scalable/apps/elowinetool.svg $(ICONS_DIR)/
	-gtk-update-icon-cache -f -t $(ICON_THEME_DIR)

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
