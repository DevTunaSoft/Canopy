/* Minimal FFI parity caller for canopy_launch_rank().
 *
 * Reads line-framed cases from stdin, one case per line:
 *
 *   <query-length>\t<query>\t<title-count>\t<title-0>\t<title-1>...
 *
 * lengths and counts are decimal; fields are tab separated and carry raw
 * UTF-8 (a title is the text between tabs, so a title/query cannot contain
 * a tab or newline in this harness; tabs inside them are control chars the
 * corpus never uses). For each case it calls canopy_launch_rank() once,
 * verifies canopy_launch_rank_reads() advanced by exactly one, and writes
 * one line to stdout:
 *
 *   <count>\t<ranked-0>\t<ranked-1>...    (count = -1 on failure)
 *
 * The Python driver (rank_parity_driver.py) owns the corpus and the
 * comparison against the QML reference transliteration; this program is
 * only the C face of the Rust staticlib. Build: gcc -O2 -I<include>
 * rank_parity_caller.c <libcanopy_launch_capi.a> -o rank_parity_caller
 * (-lws2_32 -luserenv -lntdll -lsynchronization on MinGW/UCRT; harmless
 * elsewhere in spirit).
 */
#include "canopy_launch.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *read_line(FILE *fp) {
    size_t cap = 1 << 12, len = 0;
    int c;
    char *buf = malloc(cap);
    if (!buf) return NULL;
    while ((c = fgetc(fp)) != EOF) {
        if (c == '\n') break;
        if (len + 1 >= cap) {
            cap *= 2;
            char *next = realloc(buf, cap);
            if (!next) { free(buf); return NULL; }
            buf = next;
        }
        buf[len++] = (char)c;
    }
    if (c == EOF && len == 0) { free(buf); return NULL; }
    if (len > 0 && buf[len - 1] == '\r') len--; /* CRLF tolerance */
    buf[len] = '\0';
    return buf;
}

int main(void) {
    static char titles_buf[1 << 20];
    static char out_buf[1 << 20];
    char *line;
    /* Binary mode so raw UTF-8 bytes pass through untouched on Windows. */
    setvbuf(stdin, NULL, _IOFBF, 1 << 16);
    setvbuf(stdout, NULL, _IOFBF, 1 << 16);
    while ((line = read_line(stdin)) != NULL) {
        char *p = line;
        long qlen = strtol(p, &p, 10);
        if (*p == '\t') p++;
        if (qlen < 0 || qlen > (long)sizeof(titles_buf)) { puts("-1"); free(line); continue; }
        char *query = p;
        p += qlen;
        if (*p == '\t') p++;
        long n_titles = strtol(p, &p, 10);
        if (*p == '\t') p++;
        /* Titles are already tab-separated in the line after the count:
         * build the newline-joined titles string in place. */
        size_t used = 0;
        int ok = 1;
        for (long i = 0; i < n_titles; i++) {
            char *tab = strchr(p, '\t');
            size_t flen = tab ? (size_t)(tab - p) : strlen(p);
            if (used + flen + 2 > sizeof(titles_buf)) { ok = 0; break; }
            memcpy(titles_buf + used, p, flen);
            used += flen;
            titles_buf[used++] = '\n';
            if (!tab) break;
            p = tab + 1;
        }
        if (!ok) { puts("-1"); free(line); continue; }
        titles_buf[used] = '\0';
        /* The query field inside `line` is not NUL-terminated at its length
         * (the byte there is the tab separator on the wire). Terminate it in
         * place or Rust reads past into "\t<count>\t..." and correctly
         * rejects the tabs as control characters. */
        query[qlen] = '\0';
        uint64_t before = canopy_launch_rank_reads();
        int count = canopy_launch_rank(query, titles_buf, out_buf, sizeof(out_buf));
        uint64_t after = canopy_launch_rank_reads();
        /* count==0 with empty out is the legitimate no-match answer;
         * only a counter that did not move exactly once, or a -1, fails. */
        if (after != before + 1 || count < 0) { puts("-1"); free(line); continue; }
        fprintf(stdout, "%d", count);
        char *o = out_buf;
        for (int i = 0; i < count; i++) {
            char *nl = strchr(o, '\n');
            size_t flen = nl ? (size_t)(nl - o) : strlen(o);
            fputc('\t', stdout);
            fwrite(o, 1, flen, stdout);
            if (!nl) break;
            o = nl + 1;
        }
        fputc('\n', stdout);
        fflush(stdout);
        free(line);
    }
    return 0;
}
