/* AXIOM window host for Windows: the device glue under the AXIOM editor (ui/editor/editor.axc).
 *
 * What this file does, and nothing more:
 *   - opens a window and shows the pixels AXIOM computes (palette patches, see editor.axc);
 *   - passes raw facts to AXIOM: typed characters, key names, the clipboard on Ctrl+V, a clock tick,
 *     the window size, and closing;
 *   - three narrow services AXIOM asks for by name: run the AXIOM compiler on a file ("check"),
 *     compile and run a program ("run"), and an HTTPS POST of a JSON file to the Claude Messages
 *     API ("post"). The API key is read here from ANTHROPIC_API_KEY and never handed to AXIOM.
 * It has no layout, font, text, cursor, undo or widget logic: those are all AXIOM.
 *
 * The engine runs as a child process (axiom.exe / WindowsAdapter.exe editor.axiom) on pipes: events
 * go to its In, commands come from its Out, one line each.
 *
 * --script FILE [--ppm OUT]: no window. Feeds the events in FILE ("pause" lets 1.5 s pass and waits
 * for services), then writes the framebuffer as a binary PPM. Used by CI on Windows.
 */
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winhttp.h>
#include <shellapi.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#define WM_ENGINE (WM_APP + 1)
#define WM_ENGINE_GONE (WM_APP + 2)
#define TICK_MS 200
#define RUN_LIMIT_MS 10000

static HWND g_wnd;
static int g_script;
static HANDLE g_engine, g_engine_in, g_engine_out;
static CRITICAL_SECTION g_send_lock, g_queue_lock;
static HANDLE g_wake;                    /* set when lines arrive or a service ends (script mode) */
static volatile LONG g_services;         /* services in flight */
static volatile LONG g_engine_done;
static int g_quit_seen, g_closing;
static uint64_t g_clock_offset;          /* script mode: simulated time added to the clock */

static wchar_t g_dir[MAX_PATH];          /* folder of this executable */
static wchar_t g_tmp[MAX_PATH];          /* per-session work folder, given to AXIOM */
static wchar_t g_engine_path[MAX_PATH], g_program[MAX_PATH], g_compiler[MAX_PATH], g_manual[MAX_PATH];
static wchar_t g_python[MAX_PATH], g_file[MAX_PATH];
static char g_model[128];

/* Framebuffer: 32-bit BGRX, top-down. */
static uint32_t *g_fb;
static int g_w, g_h;
static uint32_t g_palette[10];
static BITMAPINFO g_bmi;

/* ------------------------------------------------------------------ small helpers */
static char *utf8_of(const wchar_t *w) {
    int n = WideCharToMultiByte(CP_UTF8, 0, w, -1, NULL, 0, NULL, NULL);
    char *s = malloc((size_t)(n > 0 ? n : 1));
    if (!s) return NULL;
    if (n <= 0) { s[0] = 0; return s; }
    WideCharToMultiByte(CP_UTF8, 0, w, -1, s, n, NULL, NULL);
    return s;
}
static wchar_t *wide_of(const char *s) {
    int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, NULL, 0);
    wchar_t *w = malloc(sizeof(wchar_t) * (size_t)(n > 0 ? n : 1));
    if (!w) return NULL;
    if (n <= 0) { w[0] = 0; return w; }
    MultiByteToWideChar(CP_UTF8, 0, s, -1, w, n);
    return w;
}
static int exists(const wchar_t *p) { return GetFileAttributesW(p) != INVALID_FILE_ATTRIBUTES; }
static void join_path(wchar_t *out, const wchar_t *a, const wchar_t *b) {
    _snwprintf(out, MAX_PATH, L"%s\\%s", a, b); out[MAX_PATH - 1] = 0;
}
static int first_existing(wchar_t *out, const wchar_t *env, const wchar_t *const *rel, int n) {
    if (env && GetEnvironmentVariableW(env, out, MAX_PATH) > 0 && exists(out)) return 1;
    for (int i = 0; i < n; i++) {
        wchar_t p[MAX_PATH], full[MAX_PATH];
        join_path(p, g_dir, rel[i]);
        if (GetFullPathNameW(p, MAX_PATH, full, NULL) && exists(full)) { wcscpy(out, full); return 1; }
    }
    return 0;
}
static uint64_t now_ms(void) { return GetTickCount64() + g_clock_offset; }

static int write_file(const wchar_t *path, const void *data, size_t n) {
    FILE *f = _wfopen(path, L"wb");
    if (!f) return 0;
    int ok = fwrite(data, 1, n, f) == n;
    return fclose(f) == 0 && ok;
}
static char *read_file(const wchar_t *path, size_t *n) {
    FILE *f = _wfopen(path, L"rb");
    if (!f) return NULL;
    size_t cap = 65536, len = 0;
    char *b = malloc(cap + 1);
    for (;;) {
        if (!b) { fclose(f); return NULL; }
        size_t got = fread(b + len, 1, cap - len, f);
        len += got;
        if (len < cap) break;
        cap *= 2;
        char *nb = realloc(b, cap + 1);
        if (!nb) { free(b); fclose(f); return NULL; }
        b = nb;
    }
    fclose(f);
    b[len] = 0;
    *n = len;
    return b;
}
/* A file name AXIOM gave, resolved inside the work folder. Names with separators or ".." are refused. */
static int tmp_name(wchar_t *out, const char *name) {
    if (!*name || strstr(name, "..") || strchr(name, '/') || strchr(name, '\\') || strchr(name, ':')) return 0;
    wchar_t *w = wide_of(name);
    if (!w) return 0;
    join_path(out, g_tmp, w);
    free(w);
    return 1;
}

/* ------------------------------------------------------------------ events to AXIOM */
static void send_event(const char *fmt, ...) {
    char body[1024];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(body, sizeof body, fmt, ap);
    va_end(ap);
    char line[1100];
    int n = snprintf(line, sizeof line, "%llu %s\n", (unsigned long long)now_ms(), body);
    if (n < 0 || n >= (int)sizeof line) return;
    EnterCriticalSection(&g_send_lock);
    DWORD wrote;
    WriteFile(g_engine_in, line, (DWORD)n, &wrote, NULL);
    LeaveCriticalSection(&g_send_lock);
}

/* ------------------------------------------------------------------ child processes */
/* Run cmd (in the work folder), stdin from in_path or NUL, stdout+stderr into out_path. Returns the exit
   code; -1 when it could not start; -2 when it ran past limit_ms and was stopped. */
static int run_process(wchar_t *cmd, const wchar_t *in_path, const wchar_t *out_path, DWORD limit_ms) {
    SECURITY_ATTRIBUTES sa = { sizeof sa, NULL, TRUE };
    HANDLE out = CreateFileW(out_path, GENERIC_WRITE, FILE_SHARE_READ, &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    HANDLE in = CreateFileW(in_path ? in_path : L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa,
                            OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (out == INVALID_HANDLE_VALUE || in == INVALID_HANDLE_VALUE) {
        if (out != INVALID_HANDLE_VALUE) CloseHandle(out);
        if (in != INVALID_HANDLE_VALUE) CloseHandle(in);
        return -1;
    }
    STARTUPINFOW si; PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si); ZeroMemory(&pi, sizeof pi);
    si.cb = sizeof si;
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = in; si.hStdOutput = out; si.hStdError = out;
    BOOL ok = CreateProcessW(NULL, cmd, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, g_tmp, &si, &pi);
    CloseHandle(in); CloseHandle(out);
    if (!ok) return -1;
    DWORD code = (DWORD)-1;
    if (WaitForSingleObject(pi.hProcess, limit_ms) == WAIT_TIMEOUT) {
        TerminateProcess(pi.hProcess, 1);
        WaitForSingleObject(pi.hProcess, 5000);
        code = (DWORD)-2;
    } else {
        GetExitCodeProcess(pi.hProcess, &code);
    }
    CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
    return (int)code;
}
static int compile(const wchar_t *src, const wchar_t *dst, const wchar_t *log) {
    wchar_t cmd[4 * MAX_PATH + 64];
    _snwprintf(cmd, sizeof cmd / sizeof cmd[0], L"\"%s\" -I \"%s\" \"%s\" -o \"%s\"", g_python, g_compiler, src, dst);
    cmd[sizeof cmd / sizeof cmd[0] - 1] = 0;
    int rc = run_process(cmd, NULL, log, 60000);
    if (rc == -1) {
        const char *msg = "The AXIOM compiler could not be started. Install Python 3 (python.org) or set AXIOM_PYTHON.\n";
        write_file(log, msg, strlen(msg));
    }
    return rc;
}

/* ------------------------------------------------------------------ services */
typedef struct { char verb[8]; long id; wchar_t a[MAX_PATH], b[MAX_PATH]; } Job;

static int post_claude(const wchar_t *req_path, const wchar_t *resp_path);

static DWORD WINAPI service(LPVOID arg) {
    Job *j = arg;
    if (!strcmp(j->verb, "check")) {
        wchar_t out[MAX_PATH];
        join_path(out, g_tmp, L"check.axiom");
        int rc = compile(j->a, out, j->b);
        send_event("checked %ld %d", j->id, rc < 0 ? 1 : rc);
    } else if (!strcmp(j->verb, "run")) {
        wchar_t prog[MAX_PATH];
        join_path(prog, g_tmp, L"run.axiom");
        int rc = compile(j->a, prog, j->b);
        if (rc == 0) {
            wchar_t cmd[2 * MAX_PATH + 16];
            _snwprintf(cmd, sizeof cmd / sizeof cmd[0], L"\"%s\" \"%s\"", g_engine_path, prog);
            cmd[sizeof cmd / sizeof cmd[0] - 1] = 0;
            rc = run_process(cmd, NULL, j->b, RUN_LIMIT_MS);
            if (rc == -2) {
                size_t n = 0; char *t = read_file(j->b, &n);
                const char *msg = "\n[stopped after 10 seconds]\n";
                if (t) {
                    char *all = malloc(n + strlen(msg) + 1);
                    if (all) { memcpy(all, t, n); memcpy(all + n, msg, strlen(msg)); write_file(j->b, all, n + strlen(msg)); free(all); }
                    free(t);
                }
                rc = 124;
            }
        }
        send_event("ran %ld %d", j->id, rc < 0 ? 1 : rc);
    } else if (!strcmp(j->verb, "post")) {
        int status = post_claude(j->a, j->b);
        send_event("posted %ld %d", j->id, status);
    }
    free(j);
    InterlockedDecrement(&g_services);
    SetEvent(g_wake);
    return 0;
}

static void error_reply(const wchar_t *resp_path, const char *message) {
    char body[1024];
    int n = snprintf(body, sizeof body, "{\"type\":\"error\",\"error\":{\"type\":\"host_error\",\"message\":\"%s\"}}", message);
    if (n > 0) write_file(resp_path, body, (size_t)n);
}

/* HTTPS POST of the request file to the Messages API; the reply body goes to resp_path. */
static int post_claude(const wchar_t *req_path, const wchar_t *resp_path) {
    wchar_t fake[MAX_PATH];
    if (GetEnvironmentVariableW(L"AXIOM_EDITOR_FAKE_REPLY", fake, MAX_PATH) > 0) {
        size_t n = 0; char *t = read_file(fake, &n);
        if (!t) { error_reply(resp_path, "AXIOM_EDITOR_FAKE_REPLY cannot be read."); return 0; }
        write_file(resp_path, t, n); free(t);
        return 200;
    }
    char key[512];
    DWORD kn = GetEnvironmentVariableA("ANTHROPIC_API_KEY", key, sizeof key);
    if (kn == 0 || kn >= sizeof key) {
        error_reply(resp_path, "ANTHROPIC_API_KEY is not set. Set it (setx ANTHROPIC_API_KEY ...) and start the editor again.");
        return 0;
    }
    size_t blen = 0;
    char *body = read_file(req_path, &blen);
    if (!body) { error_reply(resp_path, "The request file could not be read."); return 0; }

    int status = 0;
    HINTERNET s = WinHttpOpen(L"axiom-editor/0.1", WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY, WINHTTP_NO_PROXY_NAME,
                              WINHTTP_NO_PROXY_BYPASS, 0);
    HINTERNET c = s ? WinHttpConnect(s, L"api.anthropic.com", INTERNET_DEFAULT_HTTPS_PORT, 0) : NULL;
    HINTERNET r = c ? WinHttpOpenRequest(c, L"POST", L"/v1/messages", NULL, WINHTTP_NO_REFERER,
                                         WINHTTP_DEFAULT_ACCEPT_TYPES, WINHTTP_FLAG_SECURE) : NULL;
    if (r) {
        WinHttpSetTimeouts(r, 10000, 10000, 30000, 300000);
        wchar_t *wkey = wide_of(key);
        wchar_t headers[1024];
        _snwprintf(headers, 1024,
                   L"content-type: application/json\r\nanthropic-version: 2026-10-21\r\n"
                   L"anthropic-beta: server-side-fallback-2026-07-01\r\nx-api-key: %s\r\n", wkey ? wkey : L"");
        headers[1023] = 0;
        if (wkey) { SecureZeroMemory(wkey, wcslen(wkey) * sizeof(wchar_t)); free(wkey); }
        BOOL ok = WinHttpSendRequest(r, headers, (DWORD)-1L, body, (DWORD)blen, (DWORD)blen, 0) &&
                  WinHttpReceiveResponse(r, NULL);
        SecureZeroMemory(headers, sizeof headers);
        if (ok) {
            DWORD code = 0, size = sizeof code;
            WinHttpQueryHeaders(r, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER, WINHTTP_HEADER_NAME_BY_INDEX,
                                &code, &size, WINHTTP_NO_HEADER_INDEX);
            size_t cap = 65536, len = 0;
            char *buf = malloc(cap);
            for (;;) {
                DWORD avail = 0, got = 0;
                if (!buf || !WinHttpQueryDataAvailable(r, &avail) || avail == 0) break;
                if (len + avail > cap) {
                    while (len + avail > cap) cap *= 2;
                    char *nb = realloc(buf, cap);
                    if (!nb) { free(buf); buf = NULL; break; }
                    buf = nb;
                }
                if (!WinHttpReadData(r, buf + len, avail, &got) || got == 0) break;
                len += got;
            }
            if (buf) { write_file(resp_path, buf, len); free(buf); status = (int)code; }
            else error_reply(resp_path, "Out of memory reading Claude's reply.");
        } else {
            char msg[160];
            snprintf(msg, sizeof msg, "Could not reach api.anthropic.com (Windows error %lu).", GetLastError());
            error_reply(resp_path, msg);
        }
    } else {
        error_reply(resp_path, "Could not open an HTTPS connection.");
    }
    SecureZeroMemory(key, sizeof key);
    if (r) WinHttpCloseHandle(r);
    if (c) WinHttpCloseHandle(c);
    if (s) WinHttpCloseHandle(s);
    free(body);
    return status;
}

static void start_service(const char *verb, const char *rest) {
    Job *j = calloc(1, sizeof *j);
    char a[512], b[512];
    if (!j) return;
    if (sscanf(rest, "%ld %511s %511s", &j->id, a, b) != 3 || !tmp_name(j->a, a) || !tmp_name(j->b, b)) { free(j); return; }
    strncpy(j->verb, verb, sizeof j->verb - 1);
    InterlockedIncrement(&g_services);
    HANDLE t = CreateThread(NULL, 0, service, j, 0, NULL);
    if (t) CloseHandle(t);
    else { free(j); InterlockedDecrement(&g_services); }
}

/* ------------------------------------------------------------------ commands from AXIOM */
typedef struct Line { struct Line *next; size_t n; char text[1]; } Line;
static Line *g_head, *g_tail;

static void fill(int x, int y, int w, int h, uint32_t c) {
    for (int yy = y < 0 ? 0 : y; yy < y + h && yy < g_h; yy++)
        for (int xx = x < 0 ? 0 : x; xx < x + w && xx < g_w; xx++) g_fb[(size_t)yy * g_w + xx] = c;
}
static uint32_t colour(char k) { return (k >= '0' && k <= '9') ? g_palette[k - '0'] : 0x00ff00ff; }

static void command(char *s, size_t n) {
    char *sp = memchr(s, ' ', n);
    size_t vn = sp ? (size_t)(sp - s) : n;
    char *rest = sp ? sp + 1 : s + n;
    if (vn == 2 && !memcmp(s, "px", 2)) {
        int x, y, w, h, used = 0;
        if (sscanf(rest, "%d %d %d %d %n", &x, &y, &w, &h, &used) != 4 || w <= 0 || h <= 0) return;
        const char *d = rest + used;
        if ((size_t)(s + n - d) < (size_t)w * (size_t)h) return;
        for (int r = 0; r < h; r++) {
            int yy = y + r;
            if (yy < 0 || yy >= g_h) continue;
            for (int c = 0; c < w; c++) {
                int xx = x + c;
                if (xx >= 0 && xx < g_w) g_fb[(size_t)yy * g_w + xx] = colour(d[(size_t)r * w + c]);
            }
        }
    } else if (vn == 4 && !memcmp(s, "fill", 4)) {
        int x, y, w, h; char k;
        if (sscanf(rest, "%d %d %d %d %c", &x, &y, &w, &h, &k) == 5) fill(x, y, w, h, colour(k));
    } else if (vn == 7 && !memcmp(s, "palette", 7)) {
        int k, r, g, b;
        if (sscanf(rest, "%d %d %d %d", &k, &r, &g, &b) == 4 && k >= 0 && k <= 9)
            g_palette[k] = ((uint32_t)(r & 255) << 16) | ((uint32_t)(g & 255) << 8) | (uint32_t)(b & 255);
    } else if (vn == 4 && !memcmp(s, "show", 4)) {
        if (g_wnd) InvalidateRect(g_wnd, NULL, FALSE);
    } else if ((vn == 5 && !memcmp(s, "check", 5)) || (vn == 4 && !memcmp(s, "post", 4)) || (vn == 3 && !memcmp(s, "run", 3))) {
        char verb[8] = {0};
        memcpy(verb, s, vn);
        start_service(verb, rest);
    } else if (vn == 4 && !memcmp(s, "quit", 4)) {
        g_quit_seen = 1;
    }
}

static void drain(void) {
    for (;;) {
        EnterCriticalSection(&g_queue_lock);
        Line *l = g_head;
        if (l) { g_head = l->next; if (!g_head) g_tail = NULL; }
        LeaveCriticalSection(&g_queue_lock);
        if (!l) break;
        command(l->text, l->n);
        free(l);
    }
}

static DWORD WINAPI reader(LPVOID arg) {
    (void)arg;
    size_t cap = 1 << 16, len = 0;
    char *buf = malloc(cap);
    char chunk[65536];
    DWORD got;
    while (buf && ReadFile(g_engine_out, chunk, sizeof chunk, &got, NULL) && got > 0) {
        for (DWORD i = 0; i < got; i++) {
            if (chunk[i] == '\n') {
                Line *l = malloc(sizeof *l + len);
                if (l) {
                    memcpy(l->text, buf, len); l->text[len] = 0; l->n = len; l->next = NULL;
                    EnterCriticalSection(&g_queue_lock);
                    if (g_tail) g_tail->next = l; else g_head = l;
                    g_tail = l;
                    LeaveCriticalSection(&g_queue_lock);
                }
                len = 0;
            } else {
                if (len + 1 >= cap) {
                    char *nb = realloc(buf, cap * 2);
                    if (!nb) { len = 0; continue; }
                    buf = nb; cap *= 2;
                }
                buf[len++] = chunk[i];
            }
        }
        SetEvent(g_wake);
        if (g_wnd) PostMessageW(g_wnd, WM_ENGINE, 0, 0);
    }
    free(buf);
    InterlockedExchange(&g_engine_done, 1);
    SetEvent(g_wake);
    if (g_wnd) PostMessageW(g_wnd, WM_ENGINE_GONE, 0, 0);
    return 0;
}

/* ------------------------------------------------------------------ setup */
static int start_engine(void) {
    SECURITY_ATTRIBUTES sa = { sizeof sa, NULL, TRUE };
    HANDLE in_r, in_w, out_r, out_w;
    if (!CreatePipe(&in_r, &in_w, &sa, 0) || !CreatePipe(&out_r, &out_w, &sa, 1 << 20)) return 0;
    SetHandleInformation(in_w, HANDLE_FLAG_INHERIT, 0);
    SetHandleInformation(out_r, HANDLE_FLAG_INHERIT, 0);
    wchar_t log[MAX_PATH];
    join_path(log, g_tmp, L"engine.log");
    HANDLE err = CreateFileW(log, GENERIC_WRITE, FILE_SHARE_READ, &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    STARTUPINFOW si; PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si); ZeroMemory(&pi, sizeof pi);
    si.cb = sizeof si;
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = in_r; si.hStdOutput = out_w; si.hStdError = err;
    wchar_t cmd[2 * MAX_PATH + 16];
    _snwprintf(cmd, sizeof cmd / sizeof cmd[0], L"\"%s\" \"%s\"", g_engine_path, g_program);
    cmd[sizeof cmd / sizeof cmd[0] - 1] = 0;
    BOOL ok = CreateProcessW(NULL, cmd, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, g_tmp, &si, &pi);
    CloseHandle(in_r); CloseHandle(out_w);
    if (err != INVALID_HANDLE_VALUE) CloseHandle(err);
    if (!ok) return 0;
    CloseHandle(pi.hThread);
    g_engine = pi.hProcess; g_engine_in = in_w; g_engine_out = out_r;
    HANDLE t = CreateThread(NULL, 0, reader, NULL, 0, NULL);
    if (t) CloseHandle(t);
    return 1;
}

static void resize_fb(int w, int h) {
    if (w < 1) w = 1;
    if (h < 1) h = 1;
    uint32_t *fb = calloc((size_t)w * (size_t)h, sizeof *fb);
    if (!fb) return;
    free(g_fb);
    g_fb = fb; g_w = w; g_h = h;
    ZeroMemory(&g_bmi, sizeof g_bmi);
    g_bmi.bmiHeader.biSize = sizeof g_bmi.bmiHeader;
    g_bmi.bmiHeader.biWidth = w;
    g_bmi.bmiHeader.biHeight = -h;
    g_bmi.bmiHeader.biPlanes = 1;
    g_bmi.bmiHeader.biBitCount = 32;
    g_bmi.bmiHeader.biCompression = BI_RGB;
}

static int configure(int argc, wchar_t **argv, int *script_at) {
    GetModuleFileNameW(NULL, g_dir, MAX_PATH);
    wchar_t *slash = wcsrchr(g_dir, L'\\');
    if (slash) *slash = 0;
    static const wchar_t *const engines[] = { L"axiom.exe", L"WindowsAdapter.exe", L"..\\..\\..\\axiom_adapter\\WindowsAdapter.exe" };
    static const wchar_t *const programs[] = { L"editor.axiom" };
    static const wchar_t *const compilers[] = { L"compiler\\axc.py", L"..\\..\\..\\compiler\\axc.py" };
    static const wchar_t *const manuals[] = { L"AXIOM_Language_Manual_v0_5.md", L"..\\..\\..\\docs\\AXIOM_Language_Manual_v0_5.md" };
    if (!first_existing(g_engine_path, L"AXIOM_ENGINE", engines, 3)) return MessageBoxW(NULL, L"AXIOM engine not found next to the editor (axiom.exe or WindowsAdapter.exe). Set AXIOM_ENGINE.", L"AXIOM editor", MB_ICONERROR), 0;
    if (!first_existing(g_program, L"AXIOM_EDITOR_PROGRAM", programs, 1)) return MessageBoxW(NULL, L"editor.axiom not found next to the editor. Build it with build.cmd.", L"AXIOM editor", MB_ICONERROR), 0;
    if (!first_existing(g_compiler, L"AXIOM_COMPILER", compilers, 2)) g_compiler[0] = 0;
    if (!first_existing(g_manual, L"AXIOM_MANUAL", manuals, 2)) g_manual[0] = 0;
    if (!GetEnvironmentVariableW(L"AXIOM_PYTHON", g_python, MAX_PATH)) wcscpy(g_python, L"python");
    char model[128];
    DWORD mn = GetEnvironmentVariableA("AXIOM_EDITOR_MODEL", model, sizeof model);
    strcpy(g_model, (mn > 0 && mn < sizeof model) ? model : "claude-opus-5-5");

    wchar_t base[MAX_PATH];
    GetTempPathW(MAX_PATH, base);
    _snwprintf(g_tmp, MAX_PATH, L"%saxiom-editor-%lu", base, GetCurrentProcessId());
    g_tmp[MAX_PATH - 1] = 0;
    CreateDirectoryW(g_tmp, NULL);

    g_file[0] = 0;
    for (int i = 1; i < argc; i++) {
        if (!wcscmp(argv[i], L"--script") && i + 1 < argc) { *script_at = ++i; continue; }
        if (!wcscmp(argv[i], L"--ppm") && i + 1 < argc) { i++; continue; }
        GetFullPathNameW(argv[i], MAX_PATH, g_file, NULL);
    }
    if (!g_file[0]) {
        wchar_t docs[MAX_PATH];
        if (!GetEnvironmentVariableW(L"USERPROFILE", docs, MAX_PATH)) wcscpy(docs, g_tmp);
        _snwprintf(g_file, MAX_PATH, L"%s\\Documents\\untitled.axc", docs);
        g_file[MAX_PATH - 1] = 0;
    }
    return 1;
}

static void send_setup(int w, int h) {
    char *s;
    if ((s = utf8_of(g_tmp))) { send_event("tmp %s", s); free(s); }
    send_event("model %s", g_model);
    if (g_manual[0] && (s = utf8_of(g_manual))) { send_event("manual %s", s); free(s); }
    if ((s = utf8_of(g_file))) { send_event("file %s", s); free(s); }
    send_event("size %d %d", w, h);
}

/* ------------------------------------------------------------------ window */
static void send_char(wchar_t c) {
    static wchar_t high;
    wchar_t w[3] = {0};
    if (c >= 0xD800 && c <= 0xDBFF) { high = c; return; }
    if (c >= 0xDC00 && c <= 0xDFFF) { if (!high) return; w[0] = high; w[1] = c; high = 0; }
    else w[0] = c;
    char *s = utf8_of(w);
    if (s) { send_event("char %s", s); free(s); }
}

static void paste(void) {
    if (!OpenClipboard(g_wnd)) return;
    HANDLE h = GetClipboardData(CF_UNICODETEXT);
    wchar_t *w = h ? GlobalLock(h) : NULL;
    if (w) {
        char *s = utf8_of(w);
        if (s) {
            size_t n = 0;
            for (char *p = s; *p; p++) if (*p != '\r') s[n++] = *p;
            wchar_t path[MAX_PATH];
            join_path(path, g_tmp, L"clip.txt");
            if (write_file(path, s, n)) send_event("pasted");
            free(s);
        }
        GlobalUnlock(h);
    }
    CloseClipboard();
}

static LRESULT CALLBACK wndproc(HWND wnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_ENGINE:
        drain();
        if (g_quit_seen) DestroyWindow(wnd);
        return 0;
    case WM_ENGINE_GONE:
        drain();
        if (!g_closing && !g_quit_seen) {
            wchar_t log[MAX_PATH]; size_t n = 0;
            join_path(log, g_tmp, L"engine.log");
            char *t = read_file(log, &n);
            wchar_t *wt = wide_of(t ? t : "");
            wchar_t text[2048];
            _snwprintf(text, 2048, L"The AXIOM engine stopped.\n\n%s", wt ? wt : L"");
            text[2047] = 0;
            MessageBoxW(wnd, text, L"AXIOM editor", MB_ICONERROR);
            free(t); free(wt);
        }
        DestroyWindow(wnd);
        return 0;
    case WM_TIMER:
        if (wp == 1) send_event("tick");
        else if (wp == 2) DestroyWindow(wnd);    /* closing took too long */
        return 0;
    case WM_SIZE: {
        int w = LOWORD(lp), h = HIWORD(lp);
        if (w > 0 && h > 0 && (w != g_w || h != g_h)) { resize_fb(w, h); send_event("size %d %d", w, h); }
        return 0;
    }
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(wnd, &ps);
        if (g_fb) SetDIBitsToDevice(dc, 0, 0, (DWORD)g_w, (DWORD)g_h, 0, 0, 0, (UINT)g_h, g_fb, &g_bmi, DIB_RGB_COLORS);
        EndPaint(wnd, &ps);
        return 0;
    }
    case WM_ERASEBKGND:
        return 1;
    case WM_CHAR: {
        wchar_t c = (wchar_t)wp;
        int shift = GetKeyState(VK_SHIFT) < 0;
        switch (c) {
        case 26: send_event(shift ? "key redo" : "key undo"); break;   /* Ctrl+Z, Ctrl+Shift+Z */
        case 25: send_event("key redo"); break;                         /* Ctrl+Y */
        case 19: send_event("key save"); break;                         /* Ctrl+S */
        case 22: paste(); break;                                        /* Ctrl+V */
        case 13: send_event("key enter"); break;
        case 8: send_event("key back"); break;
        case 9: send_event("key tab"); break;
        case 27: send_event("key esc"); break;
        default: if (c >= 32 && c != 127) send_char(c);
        }
        return 0;
    }
    case WM_KEYDOWN: {
        const char *k = NULL;
        switch (wp) {
        case VK_LEFT: k = "left"; break;   case VK_RIGHT: k = "right"; break;
        case VK_UP: k = "up"; break;       case VK_DOWN: k = "down"; break;
        case VK_HOME: k = "home"; break;   case VK_END: k = "end"; break;
        case VK_PRIOR: k = "pgup"; break;  case VK_NEXT: k = "pgdn"; break;
        case VK_DELETE: k = "del"; break;  case VK_F5: k = "run"; break;
        }
        if (k) { send_event("key %s", k); return 0; }
        break;
    }
    case WM_CLOSE:
        if (!g_closing) { g_closing = 1; send_event("close"); SetTimer(wnd, 2, 5000, NULL); }
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(wnd, msg, wp, lp);
}

static int run_window(HINSTANCE inst) {
    WNDCLASSW wc;
    ZeroMemory(&wc, sizeof wc);
    wc.lpfnWndProc = wndproc;
    wc.hInstance = inst;
    wc.hCursor = LoadCursor(NULL, IDC_IBEAM);
    wc.hIcon = LoadIcon(NULL, IDI_APPLICATION);
    wc.lpszClassName = L"AxiomEditor";
    RegisterClassW(&wc);
    wchar_t title[MAX_PATH + 32];
    _snwprintf(title, MAX_PATH + 32, L"AXIOM editor - %s", g_file);
    title[MAX_PATH + 31] = 0;
    RECT r = { 0, 0, 1200, 756 };
    AdjustWindowRect(&r, WS_OVERLAPPEDWINDOW, FALSE);
    resize_fb(1200, 756);
    g_wnd = CreateWindowW(L"AxiomEditor", title, WS_OVERLAPPEDWINDOW, CW_USEDEFAULT, CW_USEDEFAULT,
                          r.right - r.left, r.bottom - r.top, NULL, NULL, inst, NULL);
    if (!g_wnd) return 1;
    if (!start_engine()) {
        MessageBoxW(g_wnd, L"The AXIOM engine could not be started.", L"AXIOM editor", MB_ICONERROR);
        return 1;
    }
    RECT cr;
    GetClientRect(g_wnd, &cr);
    resize_fb(cr.right - cr.left, cr.bottom - cr.top);
    send_setup(g_w, g_h);
    ShowWindow(g_wnd, SW_SHOWDEFAULT);
    SetTimer(g_wnd, 1, TICK_MS, NULL);
    MSG m;
    while (GetMessageW(&m, NULL, 0, 0) > 0) { TranslateMessage(&m); DispatchMessageW(&m); }
    CloseHandle(g_engine_in);
    WaitForSingleObject(g_engine, 3000);
    return 0;
}

/* ------------------------------------------------------------------ script mode (CI) */
/* Process output until the engine has been quiet for 400 ms and no service is running. */
static void pump(void) {
    for (;;) {
        DWORD r = WaitForSingleObject(g_wake, 400);
        drain();
        if (r == WAIT_TIMEOUT && g_services == 0) return;
        if (g_engine_done) { drain(); return; }
    }
}

static int run_script(const wchar_t *script, const wchar_t *ppm) {
    resize_fb(960, 540);
    if (!start_engine()) { fprintf(stderr, "engine could not be started\n"); return 2; }
    send_setup(g_w, g_h);
    pump();
    size_t n = 0;
    char *text = read_file(script, &n);
    if (!text) { fprintf(stderr, "script not readable\n"); return 2; }
    for (char *line = strtok(text, "\r\n"); line; line = strtok(NULL, "\r\n")) {
        if (!strcmp(line, "pause")) {
            g_clock_offset += 1500;
            send_event("tick");
            pump();
            pump();
        } else {
            g_clock_offset += 50;
            send_event("%s", line);
            pump();
        }
        if (g_engine_done) break;
    }
    free(text);
    if (!g_engine_done) { send_event("close"); pump(); }
    CloseHandle(g_engine_in);
    DWORD code = 1;
    WaitForSingleObject(g_engine, 10000);
    GetExitCodeProcess(g_engine, &code);
    if (ppm) {
        FILE *f = _wfopen(ppm, L"wb");
        if (f) {
            fprintf(f, "P6\n%d %d\n255\n", g_w, g_h);
            for (size_t i = 0; i < (size_t)g_w * (size_t)g_h; i++) {
                unsigned char px[3] = { (unsigned char)(g_fb[i] >> 16), (unsigned char)(g_fb[i] >> 8), (unsigned char)g_fb[i] };
                fwrite(px, 1, 3, f);
            }
            fclose(f);
        }
    }
    printf("engine exit %lu, quit %s\n", (unsigned long)code, g_quit_seen ? "seen" : "missing");
    return (code == 0 && g_quit_seen) ? 0 : 1;
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR cmdline, int show) {
    (void)prev; (void)cmdline; (void)show;
    int argc = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    InitializeCriticalSection(&g_send_lock);
    InitializeCriticalSection(&g_queue_lock);
    g_wake = CreateEventW(NULL, FALSE, FALSE, NULL);
    int script_at = 0;
    if (!argv || !configure(argc, argv, &script_at)) return 1;
    if (script_at) {
        const wchar_t *ppm = NULL;
        for (int i = 1; i + 1 < argc; i++) if (!wcscmp(argv[i], L"--ppm")) ppm = argv[i + 1];
        g_script = 1;
        return run_script(argv[script_at], ppm);
    }
    return run_window(inst);
}
