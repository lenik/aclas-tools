# SPDX-License-Identifier: AGPL-3.0-or-later
# Build sdist + wheel for PyPI (and for Meson .dist-info install).

include ../lib/common.mk

NAME    := aclas-tools
KIND    := pypi
OUTDIR  := $(CURDIR)/out
PYTHON  ?= /usr/bin/python3

.PHONY: all local wheel sdist clean

all:
	"$(HOST_SH)" run $(KIND) -- $(MAKE) -C "$(CURDIR)" local

local: wheel sdist

wheel sdist:
	mkdir -p "$(OUTDIR)"
	# Clear PYTHONPATH so zfr's build.py cannot shadow pep517 ``build``.
	env -u PYTHONPATH -u PYTHONHOME $(PYTHON) -m build \
		--outdir "$(OUTDIR)" --no-isolation "$(SRCDIR)"

clean:
	rm -rf "$(OUTDIR)" "$(SRCDIR)/dist" "$(SRCDIR)"/*.egg-info \
		"$(SRCDIR)/src"/*.egg-info "$(SRCDIR)/build"
