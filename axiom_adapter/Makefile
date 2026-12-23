CC ?= cc
.DEFAULT_GOAL := axiom-host
CFLAGS ?= -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror
# AX_TLS=none builds without OpenSSL (no https).
AX_TLS ?= openssl
ifeq ($(AX_TLS),none)
TLS_FLAGS = -DAX_NO_TLS -DAX_NO_CRYPTO
TLS_LIBS =
else
TLS_FLAGS =
TLS_LIBS = -lssl -lcrypto
endif
LDLIBS_HOST ?=
SOURCES = axiom_runtime.c axiom_vm2.c axiom_num.c axiom_trace.c axiom_net.c axiom_web.c axiom_dhmp_msg.c axiom_crypto.c axiom_dhmp_psk.c axiom_dhmp_handshake.c axiom_dhmp.c axiom_dhmp_carrier.c axiom_dhmp_session.c axiom_dhmp_mailbox.c console_host.c ../axiom_memory/axiom_memory.c

.PHONY: test sanitize clean
axiom-host-memory: override CFLAGS += -DAX_MEMORY_STATS
axiom-host axiom-host-memory: $(SOURCES) axiom_vm_stats.h axiom_registry.h axiom_runtime.h axiom_num.h axiom_trace.h axiom_net.h axiom_web.h axiom_dhmp_msg.h axiom_dhmp.h axiom_dhmp_carrier.h axiom_dhmp_session.h ../axiom_memory/axiom_memory.h
	$(CC) $(CFLAGS) $(TLS_FLAGS) -I../axiom_memory $(SOURCES) -o $@ $(TLS_LIBS) $(LDLIBS_HOST)
# Screen support on Linux/X11: make axiom-host-x11
axiom-host-x11: $(SOURCES) axiom_vm_stats.h axiom_registry.h axiom_runtime.h axiom_num.h axiom_net.h axiom_web.h axiom_dhmp_msg.h axiom_dhmp.h axiom_dhmp_carrier.h axiom_dhmp_session.h ../axiom_memory/axiom_memory.h
	$(CC) $(CFLAGS) $(TLS_FLAGS) -DAX_X11 -I../axiom_memory $(SOURCES) -o $@ -lX11 $(TLS_LIBS) $(LDLIBS_HOST)
test_runtime: axiom_vm_stats.h axiom_registry.h axiom_runtime.c axiom_vm2.c axiom_num.c test_runtime.c ../axiom_memory/axiom_memory.c
	$(CC) $(CFLAGS) -I../axiom_memory axiom_runtime.c axiom_vm2.c axiom_num.c test_runtime.c ../axiom_memory/axiom_memory.c -o $@
# AXIOM fixture test: tools/host_fixtures_test.axc encodes the 97 host CLI fixture cases (AXM
# records, Unicode, huge integers, malformed input, issue codes, 5000 replacements, strict
# prefixes) with @File/>File, runs this host with run_process and checks exit code, stdout and
# stderr. The AXIOM runner is built from the repository root by `sh tools/test/build.sh`; on a
# non-ARM64 host it runs under qemu-aarch64. Override AXIOM_TEST or AXIOM_TEST_PREFIX if needed.
AXIOM_TEST ?= ../tools/test/build/axiom-test
HOST_FIXTURES_TEST ?= tools/host_fixtures_test.axc
ifeq ($(shell uname -m),aarch64)
AXIOM_TEST_PREFIX ?=
else
AXIOM_TEST_PREFIX ?= qemu-aarch64
endif
test: axiom-host test_runtime
	./test_runtime
	@test -x "$(AXIOM_TEST)" || { echo "missing $(AXIOM_TEST): run 'sh tools/test/build.sh' in the repository root first"; exit 1; }
	@test -f "$(HOST_FIXTURES_TEST)" || { echo "missing $(HOST_FIXTURES_TEST)"; exit 1; }
	$(AXIOM_TEST_PREFIX) "$(AXIOM_TEST)" --root=.. --timeout=300 "$(HOST_FIXTURES_TEST)"
sanitize:
	$(CC) -std=c11 -g -O1 -Wall -Wextra -Wpedantic -Werror -fsanitize=address,undefined -fno-omit-frame-pointer -I../axiom_memory axiom_runtime.c axiom_vm2.c axiom_num.c test_runtime.c ../axiom_memory/axiom_memory.c -o test_runtime_sanitize
	./test_runtime_sanitize
clean:
	rm -f axiom-host axiom-host-memory axiom-host-x11 test_runtime test_runtime_sanitize

# Standalone DHMP wire conformance; no sockets, external libraries or .NET.
.PHONY: test-dhmp
test_dhmp: axiom_dhmp.c axiom_dhmp.h test_dhmp.c
	$(CC) $(CFLAGS) axiom_dhmp.c test_dhmp.c -o $@
test-dhmp: test_dhmp
	./test_dhmp

# Linux carrier rehearsal; native socket execution without raw privileges.
.PHONY: test-dhmp-carrier
libdhmp-test.so: axiom_dhmp.c axiom_dhmp.h axiom_dhmp_carrier.c axiom_dhmp_carrier.h axiom_dhmp_session.c axiom_dhmp_session.h
	$(CC) $(CFLAGS) -fPIC -shared axiom_dhmp.c axiom_dhmp_carrier.c axiom_dhmp_session.c -o $@
test-dhmp-carrier: libdhmp-test.so
	python3 tools/test_dhmp_carrier.py ./libdhmp-test.so

.PHONY: test-dhmp-session
test-dhmp-session: libdhmp-test.so
	python3 tools/test_dhmp_session.py ./libdhmp-test.so

# DHMP over a store-and-forward mailbox (docs/DHMP_RELAY.md); POSIX, no sockets.
.PHONY: test-dhmp-mailbox
dhmp_mailbox: dhmp_mailbox.c axiom_dhmp_mailbox.c axiom_dhmp_mailbox.h axiom_dhmp.c axiom_dhmp.h
	$(CC) $(CFLAGS) axiom_dhmp.c axiom_dhmp_mailbox.c dhmp_mailbox.c -o $@
test-dhmp-mailbox: dhmp_mailbox
	python3 tools/test_dhmp_mailbox.py ./dhmp_mailbox
# Optional OpenSSL 3 security regression; not required for base runtime.
.PHONY: test-dhmp-psk
test-dhmp-psk:
	$(CC) $(CFLAGS) axiom_crypto.c axiom_dhmp_psk.c axiom_dhmp_handshake.c test_dhmp_psk.c -o test_dhmp_psk -lcrypto
	./test_dhmp_psk

.PHONY: test-dhmp-trace
test-dhmp-trace:
	$(CC) $(CFLAGS) -I../axiom_memory axiom_trace.c axiom_runtime.c axiom_vm2.c axiom_num.c ../axiom_memory/axiom_memory.c test_dhmp_trace.c -o test_dhmp_trace
	./test_dhmp_trace
