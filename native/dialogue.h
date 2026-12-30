// SPDX-License-Identifier: MIT
// Coexisting scene, dialogue and floating message printers in the DX9 build.
#pragma once

#define PRINTED 4
typedef struct {
    uint32_t serial, length, face, revision;
    uint8_t speaker[64], text[2048];
} Dialogue;

typedef struct {
    uint32_t next, revision;
    Dialogue recent[PRINTED];
} Conversation;

static void print_line(Conversation *log, Dialogue *old, const uint8_t *text,
                       const uint8_t *speaker, DWORD n, DWORD face) {
    unsigned who = 0;
    uint8_t name[64] = {0};
    int changed;
    if (!n || n > sizeof(old->text)) {
        old->length = 0;
        return;
    }
    while (who < sizeof(name) && speaker[who]) {
        name[who] = speaker[who];
        ++who;
    }
    // An old window can stay on screen while a new speaker takes over.
    // Never reinsert it just because another window is now active.
    changed = !old->length || n < old->length || memcmp(old->text,text,old->length);
    if (!changed && n == old->length) return;
    if (changed) {
        memset(old, 0, sizeof(*old));
        if (!++log->next) ++log->next;
        old->serial = log->next;
    }
    if (who || changed) memcpy(old->speaker,name,sizeof(name));
    old->face = face;
    old->length = n;
    // The argument of a colour control may be zero. The print cursor,
    // not strlen or the script terminator, sets the upper bound.
    memcpy(old->text,text,n);
    old->revision = ++log->revision;
    log->recent[old->revision % PRINTED] = *old;
}

static const uint32_t buffers[] = {
    0x321f41c, 0x323bd4c, 0x324278c, 0x32491c0, 0x324fbf4, 0x3256628,
    0x325d05c, 0x3263a90, 0x326a4c4, 0x3270ef8
};

static int dialogue_active(const uint8_t *host) {
    unsigned i;
    for (i = 0; i < ARRAYSIZE(buffers); ++i) {
        const uint8_t *text = host + (buffers[i] - 0x400000);
        DWORD n = *(const volatile DWORD *)(text - 0x48) - (DWORD)(uintptr_t)text;
        if (n && n <= sizeof(((Dialogue *)0)->text)) return 1;
    }
    return 0;
}

static void sample_printers(const uint8_t *host, Conversation *log) {
    static Dialogue prior[ARRAYSIZE(buffers)];
    unsigned i;
    for (i = 0; i < ARRAYSIZE(buffers); ++i) {
        const uint8_t *text = host + (buffers[i] - 0x400000);
        const volatile DWORD *cursor = (const volatile DWORD *)(text - 0x48);
        const DWORD pos = *cursor;
        const DWORD n = pos - (DWORD)(uintptr_t)text;
        uint8_t line[2048], name[64];
        DWORD face;
        if (!n || n > sizeof(line)) {
            prior[i].length = 0;
            continue;
        }
        memcpy(line,text,n);
        memcpy(name,text + sizeof(line),sizeof(name));
        face = *(const volatile DWORD *)(text + sizeof(line) + sizeof(name));
        if (*cursor == pos) print_line(log,prior+i,line,name,n,face);
    }
}
