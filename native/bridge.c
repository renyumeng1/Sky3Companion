// SPDX-License-Identifier: MIT
// LB-ARK plugin for the September 2022 Steam DX9 game.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include "reserve.h"

#if !defined(_M_IX86)
#error Build with a 32-bit x86 compiler
#endif

typedef struct {
    uint32_t state;
    float x, y, z;
} Marker;

#include "dialogue.h"

typedef struct {
    uint32_t signature, tick, scene, lock, control, menu;
    float yaw, direction;
    uint32_t ui[24];
    Marker actors[128];
    uint8_t flags[0x600];
    Progress progress;
    Dialogue recent[PRINTED];
    uint32_t paused;
    uint32_t end;
} Frame;

static uint8_t *base;
static LONG started;
static Frame frame;
// Built-in field and menu state in the supported image at 00400000.
static const uint32_t panel[] = {
    0x8dee80, 0x8d8b1c, 0x8d8ae8, 0x8d8aec,   // active window and camp tab
    0x8ebeec, 0x8ebebc, 0x8ebeb8, 0x86314c,   // Files action and focus
    0x86313c, 0x86311c, 0x863118, 0x8f2014,   // page, cursor, selection, preview
    0x87b92c, 0x87b8fc, 0x87b8f8, 0x8f2044,   // question and preview panels
    0x992030, 0x887cc0, 0x8ded88, 0x8dee5c,   // field transition and HUD
    0x9b9d0c, 0x992000, 0x2eadca4, 0x863148   // event, fade, saved play time and last slot
};

static GrowthBook growth;
static Progress progress;
static SRWLOCK progress_lock = SRWLOCK_INIT;
static volatile LONG ready;
static volatile LONG in_review;

#include "keyboard.h"
#include "encounter.h"

#ifdef SKY3_WINDOWS
#include "pc_channel.h"
#else
static WCHAR channel[MAX_PATH];

// The service prepares a validated table from the installed game. No paths,
// character addresses, stat patches or user commands are accepted from it.
static BOOL load_growth(void) {
    WCHAR name[MAX_PATH];
    HANDLE file;
    DWORD got = 0;
    BOOL valid;
    lstrcpyW(name, channel);
    lstrcatW(name, L".levels");
    file = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, NULL,
                       OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (file == INVALID_HANDLE_VALUE) return FALSE;
    valid = GetFileSize(file, NULL) == sizeof(growth) &&
            ReadFile(file, &growth, sizeof(growth), &got, NULL) &&
            got == sizeof(growth) && valid_book(&growth);
    CloseHandle(file);
    return valid;
}
#endif

#include "graphics.h"

static DWORD pane(unsigned i) {
    return *(const volatile DWORD *)(base + (panel[i] - 0x400000));
}

static int exploring(const volatile uint8_t *live) {
    return (*(const volatile DWORD *)(live + 0x26bf4) >> 16) == 0x21 &&
           !*(const volatile DWORD *)(live + 28) &&
           (*(const volatile DWORD *)(live + 36) & 0x480a0) == 0x8000 &&
           !(*(const volatile DWORD *)(live + 40) & 1) &&
           !pane(1) && !pane(4) && !pane(7) && !pane(12) &&
           !(pane(16) & 255) && !(pane(17) & 255) &&
           !(*(const volatile WORD *)(live + 0x962c + 32) & 128);
}

static void roster_at(const uint8_t *live, Roster *party) {
    memcpy(party->team, live + 0x1f42c, sizeof(party->team));
    memcpy(party->people, live + 0x1f48c, sizeof(party->people));
    memcpy(party->gear, live + 0x1fc0c, sizeof(party->gear));
}

// Process WM_TIMER on the game's own thread, never from the telemetry thread.
// Wait for two matching field samples so battle results, dialogue, transfers,
// file previews and a half-loaded party cannot trigger a level change.
static void CALLBACK on_field(HWND hwnd, UINT message, UINT_PTR timer, DWORD now) {
    static Roster previous;
    static uint32_t previous_scene;
    static Progress p;
    static int busy;
    Roster party, confirm;
    uint32_t active, scene, changed;
    unsigned goal, i;
    uint8_t *live = base + 0x2aadc90;
    (void)hwnd; (void)message; (void)timer; (void)now;
    if (busy) return;
#ifdef SKY3_WINDOWS
    render_attach();
    pc_attach_input();
    if (in_review) return;
#endif
    if (!InterlockedCompareExchange(&ready, 0, 0)) return;
    busy = 1;
#ifndef SKY3_WINDOWS
    render_attach();
#endif
    if (!p.status) p.seen = growth.seen;
    p.status = 1;
    if (!exploring(live)) {
        previous_scene = 0;
        goto report;
    }
    scene = *(volatile DWORD *)(live + 0x26bf4);
    roster_at(live, &party);
    active = active_members(&party, &goal);
    p.active = active;
    if (!active) {
        previous_scene = 0;
        p.status = 2;
        goto report;
    }
    for (i = 0; i < S3_CHARACTERS; ++i) p.levels[i] = party.people[i].level;
    p.status = 3;
    if (scene != previous_scene || memcmp(&party, &previous, sizeof(party))) {
        previous_scene = scene;
        previous = party;
        goto report;
    }
    p.seen |= active;
    p.status = 4;
    changed = catch_up(&party, &growth, p.seen);
    if (!changed) goto report;
    roster_at(live, &confirm);
    if (!exploring(live) || scene != *(volatile DWORD *)(live + 0x26bf4) ||
        memcmp(&confirm, &previous, sizeof(confirm))) goto report;
    for (i = 0; i < S3_CHARACTERS; ++i) {
        volatile Character *v;
        unsigned j;
        if (!(changed & (1u << i))) continue;
        v = (volatile Character *)(live + 0x1f48c) + i;
        v->maximum = party.people[i].maximum;
        v->current = party.people[i].current;
        v->exp = party.people[i].exp;
        for (j = 0; j < 8; ++j) v->stat[j] = party.people[i].stat[j];
        v->level = party.people[i].level;
        p.levels[i] = v->level;
    }
    previous = party;
    p.serial++;
    p.changed = changed;
    p.target = goal;
report:
    AcquireSRWLockExclusive(&progress_lock);
    progress = p;
    ReleaseSRWLockExclusive(&progress_lock);
    busy = 0;
}

#ifndef SKY3_WINDOWS
// A fresh, empty marker is maintained by the visible review window. The
// timestamp expires on its own if either helper stops responding. No player
// input, offsets or game commands are accepted through this file.
static WCHAR review_path[MAX_PATH], battle_path[MAX_PATH];
static volatile LONG review_until, battle_request;

static ULONGLONG recent_marker(const WCHAR *path, ULONGLONG age) {
    WIN32_FILE_ATTRIBUTE_DATA data;
    FILETIME now;
    ULARGE_INTEGER written, clock;
    if (GetFileAttributesExW(path, GetFileExInfoStandard, &data) &&
        !(data.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) &&
        !data.nFileSizeHigh && !data.nFileSizeLow) {
        GetSystemTimeAsFileTime(&now);
        clock.LowPart = now.dwLowDateTime;
        clock.HighPart = now.dwHighDateTime;
        written.LowPart = data.ftLastWriteTime.dwLowDateTime;
        written.HighPart = data.ftLastWriteTime.dwHighDateTime;
        if (clock.QuadPart >= written.QuadPart &&
            clock.QuadPart - written.QuadPart < age) return written.QuadPart;
    }
    return 0;
}

static void watch_review(void) {
    static ULONGLONG last;
    ULONGLONG marker = recent_marker(battle_path, 3500000ULL);
    int review = recent_marker(review_path, 9000000ULL) != 0;
    InterlockedExchange(&review_until, review ? (LONG)(GetTickCount() + 1000) : 0);
    if (marker && marker != last) {
        last = marker;
        if (!review) InterlockedExchange(&battle_request, (LONG)GetTickCount());
    }
}

static HRESULT WINAPI deck_keys(void *self, DWORD size, void *data) {
    HRESULT result = pc_keys_original(self, size, data);
    if (size == 256 && data == base + (0x995268 - 0x400000)) {
        DWORD request = (DWORD)InterlockedExchange(&battle_request, 0);
        HWND w = *(HWND volatile *)(base + (0x9bd1fc - 0x400000));
        if (FAILED(result) || !w || w != GetForegroundWindow() || review_until)
            cancel_battle();
        else battle_keys((BYTE *)data, request);
    }
    return result;
}

// Use the game's existing message loop. The publisher keeps running and
// the game resumes even if the publisher stalls or the UI goes away.
static void CALLBACK on_review(HWND hwnd, UINT message, UINT_PTR timer, DWORD now) {
    (void)hwnd; (void)message; (void)timer; (void)now;
    for (;;) {
        DWORD until = (DWORD)InterlockedCompareExchange(&review_until, 0, 0);
        if (!until || (LONG)(until - GetTickCount()) <= 0) break;
        cancel_battle();
        InterlockedExchange(&battle_request, 0);
        InterlockedExchange(&in_review, 1);
        Sleep(8);
    }
    InterlockedExchange(&in_review, 0);
    // The SteamOS helper sends only a single, expiring request. Restore the
    // original device immediately after the attempt, also on focus loss.
    if (battle_request && GetTickCount() - (DWORD)battle_request >= 500)
        InterlockedExchange(&battle_request, 0);
    if (skip.phase && GetTickCount() - skip.since > 15000) cancel_battle();
    if (battle_request || skip.phase) attach_keyboard(deck_keys);
    else if (pc_device) pc_detach_keyboard();
}
#endif

static Conversation conversation;

static void snapshot(void) {
    const volatile uint8_t *live = base + 0x2aadc90;
    const volatile uint8_t *player = live + 0x962c;
    unsigned i;
    sample_printers(base, &conversation);
    memcpy(frame.recent, conversation.recent, sizeof(frame.recent));
    frame.paused = (uint32_t)InterlockedCompareExchange(&in_review, 0, 0);
    frame.paused |= battle_status() << 8;
    frame.signature = 0x33434b53;
    frame.tick = frame.end = GetTickCount();
    frame.scene = *(const volatile DWORD *)(live + 0x26bf4);
    frame.lock = *(const volatile DWORD *)(live + 28);
    frame.control = *(const volatile DWORD *)(live + 36);
    frame.menu = *(const volatile DWORD *)(live + 40);
    frame.yaw = *(const volatile float *)(player + 120);
    frame.direction = *(const volatile float *)(player + 132);
    for (i = 0; i < ARRAYSIZE(panel); ++i)
        frame.ui[i] = pane(i);
    // Do not export object addresses. The active panel is a small enum.
    switch (frame.ui[0]) {
        case 0: break;
        case 0x8d2a60: frame.ui[0] = 1; break;
        case 0x8e5e30: frame.ui[0] = 2; break;
        default: frame.ui[0] = 3; break;
    }
    for (i = 0; i < ARRAYSIZE(frame.actors); ++i) {
        const volatile uint8_t *actor = player + i * 200;
        Marker *dst = frame.actors + i;
        dst->state = *(const volatile WORD *)(actor + 32);
        dst->x = *(const volatile float *)(actor + 68);
        dst->y = *(const volatile float *)(actor + 72);
        dst->z = *(const volatile float *)(actor + 76);
    }
    for (i = 0; i < sizeof(frame.flags); ++i)
        frame.flags[i] = live[0x26c8c + i];
    AcquireSRWLockExclusive(&progress_lock);
    frame.progress = progress;
    ReleaseSRWLockExclusive(&progress_lock);
}

#ifdef SKY3_WINDOWS
#include "pc_publish.h"
#else
static DWORD WINAPI publish(void *unused) {
    WCHAR path[96] = L"Z:\\dev\\shm\\sky3-";
    const DWORD prefix = (DWORD)lstrlenW(path);
    DWORD n, written, i, attempts = 0;
    HANDLE file;
    (void)unused;
    n = GetEnvironmentVariableW(L"SKY3_CHANNEL", path + prefix, 32);
    if (n != 12) return 0;
    for (i = prefix; i < prefix + n; ++i) {
        WCHAR c = path[i];
        if (!((c >= L'0' && c <= L'9') || (c >= L'a' && c <= L'z') ||
              (c >= L'A' && c <= L'Z'))) return 0;
    }
    file = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_DELETE, NULL,
                       OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (file == INVALID_HANDLE_VALUE) return 0;
    lstrcpyW(channel, path);
    lstrcpyW(review_path, path);
    lstrcatW(review_path, L".review");
    lstrcpyW(battle_path, path);
    lstrcatW(battle_path, L".battle");
    for (;;) {
        if (attempts < 240 && !(attempts++ % 12) && load_growth()) {
            attempts = 240;
            InterlockedExchange(&ready, 1);
        }
        watch_review();
        snapshot();
        if (SetFilePointer(file, 0, NULL, FILE_BEGIN) == INVALID_SET_FILE_POINTER ||
            !WriteFile(file, &frame, sizeof(frame), &written, NULL) || written != sizeof(frame))
            break;
        Sleep(40);
    }
    CloseHandle(file);
    return 0;
}
#endif

__declspec(dllexport) void __cdecl lb_init(void) {
    const BYTE *host = (const BYTE *)GetModuleHandleW(NULL);
    const IMAGE_DOS_HEADER *dos = (const IMAGE_DOS_HEADER *)host;
    const IMAGE_NT_HEADERS32 *nt;
    HANDLE thread;
    if (!host || dos->e_magic != IMAGE_DOS_SIGNATURE) return;
    nt = (const IMAGE_NT_HEADERS32 *)(host + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE ||
        nt->FileHeader.Machine != IMAGE_FILE_MACHINE_I386 ||
        nt->FileHeader.TimeDateStamp != 0x632ca6fb ||
        nt->OptionalHeader.SizeOfImage != 0x2fd7000 ||
        nt->OptionalHeader.ImageBase != 0x400000 ||
        InterlockedExchange(&started, 1)) return;
    base = (uint8_t *)host;
    battle_thread = GetCurrentThreadId();
    thread = CreateThread(NULL, 0, publish, NULL, 0, NULL);
    if (thread) {
        CloseHandle(thread);
        SetTimer(NULL, 0, 220, on_field);
#ifndef SKY3_WINDOWS
        SetTimer(NULL, 0, 20, on_review);
#endif
    }
}
