CC ?= cc
CFLAGS ?= -std=c11 -Wall -Wextra -Wpedantic -Werror -O2

.PHONY: test sanitize clean
test: test_memory
	./test_memory
test_memory: axiom_memory.c axiom_memory.h test_memory.c
	$(CC) $(CFLAGS) axiom_memory.c test_memory.c -o $@
sanitize:
	$(CC) -std=c11 -Wall -Wextra -Wpedantic -Werror -g -O1 -fsanitize=address,undefined -fno-omit-frame-pointer axiom_memory.c test_memory.c -o test_memory_sanitize
	./test_memory_sanitize
clean:
	rm -f test_memory test_memory_sanitize
