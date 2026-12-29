# Local test entry point (docs/CI.md): make -C tools/check [fast|full]
# The runner and the tests are AXIOM. Transitional glue, until AXIOM compiles itself (axs, #112):
# this Makefile, and compiler/axc.py to turn the listed .axc sources into .axiom programs.
ROOT := $(abspath ../..)
HOST := $(ROOT)/axiom_adapter/axiom-host
# Module roots for tests that import project modules (e.g. water.solver lives in core/physics/water).
MODULE_ROOTS := $(ROOT)/core/physics
AXC  := python3 $(ROOT)/compiler/axc.py $(addprefix --path=,$(MODULE_ROOTS))
# Wall-clock guard for the whole runner: fast stays short; full holds the long physics checks.
TIMEOUT_fast := 600
TIMEOUT_full := 3600
RP   := $(ROOT)/compiler/tests/run_program
# every program the manifest names, plus run_program's own test and its children
PROGRAMS := $(addprefix $(ROOT)/,$(shell awk '!/^#/ && NF==8 {print $$3}' manifest.txt)) \
            $(patsubst %.axc,%.axiom,$(wildcard $(RP)/*.axc)) $(ROOT)/tools/check/check.axiom

.PHONY: fast full build
fast full: build
	cd $(RP) && timeout 120 $(HOST) test.axiom > $(RP)/test.out; status=$$?; \
	  if [ $$status -eq 0 ] && cmp -s test.out test.expected; then echo "PASS run_program"; \
	  else echo "FAIL run_program (exit $$status): diff $(RP)/test.out $(RP)/test.expected"; exit 1; fi
	cd $(ROOT) && echo $@ | timeout $(TIMEOUT_$@) $(HOST) tools/check/check.axiom

build: $(HOST) $(PROGRAMS)
$(HOST): FORCE
	$(MAKE) -s -C $(ROOT)/axiom_adapter axiom-host
%.axiom: %.axc $(HOST)
	$(AXC) $< -o $@
FORCE:
# Composed sources (transitional, until the module system imports production functions in tests):
# the hosted UI lab fixture is the real counter.axc and lab.axc definitions plus GPT's assertions.
UI := $(ROOT)/ui/renderer
$(ROOT)/tools/check/ui_lab.axc: $(UI)/counter.axc $(UI)/lab.axc $(UI)/regression/lab_fixture.axc
	{ sed '/^main =/,$$d' $(UI)/counter.axc; sed '/^main =/,$$d' $(UI)/lab.axc; cat $(UI)/regression/lab_fixture.axc; } > $@

# Transitional native execution adapter; checks themselves are AXIOM.
.PHONY: native
native:
	cd $(ROOT) && python3 tools/check/native_adapter.py

# AXIOM replacement for compiler/tests/run_tests.py. compiler/axc.py is the transitional
# .axc -> .axiom compile step; the runner itself is AXIOM and runs on the host.
LEGACY := $(foreach n,step1 step2 deep step3 run_tests,$(ROOT)/compiler/tests/$(n).axiom)
.PHONY: compiler-tests
compiler-tests: $(HOST) $(LEGACY)
	cd $(ROOT) && timeout 300 $(HOST) compiler/tests/run_tests.axiom
