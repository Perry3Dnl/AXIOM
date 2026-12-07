ROOT := $(abspath ../..)
HOST ?= $(ROOT)/axiom_adapter/axiom-host-memory
N ?= 262144
UPDATE_N ?= 8192
PROGRAMS := out/concat-bytes.axiom out/concat-integers.axiom out/update-snapshots.axiom

.PHONY: profile build
profile: build
	printf '%s\n' $(N) | AXIOM_MEMORY_STATS=1 $(HOST) out/concat-bytes.axiom
	printf '%s\n' $(N) | AXIOM_MEMORY_STATS=1 $(HOST) out/concat-integers.axiom
	printf '%s\n' $(UPDATE_N) | AXIOM_MEMORY_STATS=1 $(HOST) out/update-snapshots.axiom

build: $(PROGRAMS)
	$(MAKE) -C $(ROOT)/axiom_adapter axiom-host-memory

out/%.axiom: %.axc $(ROOT)/compiler/axc.py
	mkdir -p out
	python3 $(ROOT)/compiler/axc.py $< -o $@
