/* Independent C reference: same dense/odd sieve, byte flags, no AXIOM code. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc, char **argv) {
    if (argc != 3 || (strcmp(argv[1],"dense") && strcmp(argv[1],"odd"))) return 2;
    uint64_t n = strtoull(argv[2], NULL, 10);
    int odd = !strcmp(argv[1],"odd");
    if (n < 2) { puts("0"); return 0; }
    size_t size = odd ? (n-1)/2+1 : n+1;
    unsigned char *c = calloc(size, 1);
    if (!c) return 3;
    uint64_t count = odd ? 1 : 0;
    for (size_t i = odd ? 1 : 2; i < size; ++i) {
        size_t p = odd ? 2*i+1 : i;
        if (p > n/p) break;
        if (!c[i]) {
            size_t start = odd ? (p*p-1)/2 : p*p;
            for (size_t j = start; j < size; j += p) c[j] = 1;
        }
    }
    for (size_t i = odd ? 1 : 2; i < size; ++i) count += !c[i];
    printf("%llu\n", (unsigned long long)count);
    free(c);
    return 0;
}
