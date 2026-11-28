PYTHON ?= python3

.PHONY: polaris-desktop

polaris-desktop:
	$(PYTHON) control_plane/runtime/polaris_desktop.py
