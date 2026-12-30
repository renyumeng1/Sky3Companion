// SPDX-License-Identifier: MIT
// These are temporary battle slots in the supported image, not the save roster.
#pragma once
#include "battle.h"

static BattleSkip skip;
static volatile LONG battle_busy, battle_cancelled;
static DWORD battle_thread;

static volatile Character *enemy_at(unsigned n) {
    return (volatile Character *)(base + (0x2aaf908 - 0x400000) + (n + 8) * 0x2490);
}

static Encounter encounter(void) {
    const volatile BYTE *live = base + 0x2aadc90;
    const volatile DWORD *menu = (const volatile DWORD *)(base + (0xa4fca8 - 0x400000));
    Encounter e = {0};
    unsigned i;
    e.control = *(const volatile DWORD *)(live + 36);
    if (!(e.control & 0x40000)) return e;
    e.scene = *(const volatile DWORD *)(live + 0x26bf4);
    e.lock = *(const volatile DWORD *)(live + 28);
    e.id = *(const volatile DWORD *)(base + (0xa7d63c - 0x400000));
    e.verified = e.id == *(const volatile DWORD *)(base + (0xa7d644 - 0x400000)) &&
                 e.id == *(const volatile DWORD *)(base + (0xa865b0 - 0x400000)) &&
                 *menu == 0x5f7de0 && !(*(const volatile DWORD *)(live + 40) & 1);
    e.menu = menu[3];
    e.cursor = menu[4] & 0xffff;
    e.count = menu[5];
    e.dialogue = dialogue_active(base);
    for (i = 0; i < 8; ++i) {
        const volatile Character *v = enemy_at(i);
        DWORD hp = v->current, maximum = v->maximum;
        if (!hp) continue;
        if (hp > maximum || maximum > 999999 || !v->level || v->level > 255) {
            e.verified = 0;
            break;
        }
        e.foes |= 1u << i;
    }
    return e;
}

static DWORD battle_status(void) {
    Encounter e = encounter();
    int kind = battle_kind(&e);
    if (kind == B_WAIT || kind == B_READY || kind == B_SUBMENU) {
        DWORD stopped = (DWORD)InterlockedCompareExchange(&battle_cancelled, 0, 0);
        if (InterlockedCompareExchange(&battle_busy, 0, 0)) return B_WORKING;
        if (stopped && GetTickCount() - stopped < 800) return B_CANCELLED;
    }
    return (DWORD)kind;
}

static void cancel_battle(void) {
    if (skip.phase) {
        battle_stop(&skip);
        InterlockedExchange(&battle_busy, 0);
        InterlockedExchange(&battle_cancelled, (LONG)GetTickCount());
    }
}

// Only on the game's input thread, only after an explicit, fresh request.
// The game must accept Attack and then a target. Do not touch the enemy
// until the action has actually started. Its own turn code handles rewards.
static void battle_keys(BYTE *keys, DWORD request) {
    const DWORD *binding = (const DWORD *)(base + (0x62b370 - 0x400000));
    DWORD now = GetTickCount(), accept = binding[2 * 14], up = binding[2 * 7];
    int fresh = request && now - request < 500;
    Encounter e;
    int step;
    unsigned i;
    if ((!fresh && !skip.phase) || GetCurrentThreadId() != battle_thread) return;
    if (in_review || !accept || accept >= 256 || !up || up >= 256 ||
        keys[accept] || keys[up]) {
        cancel_battle();
        return;
    }
    e = encounter();
    step = battle_step(&skip, &e, now, fresh);
    if (step == B_UP) keys[up] = 0x80;
    if (step == B_ACCEPT) keys[accept] = 0x80;
    if (step == B_FINISH) {
        Encounter check = encounter();
        if (battle_kind(&check) == B_WAIT && check.scene == e.scene &&
            check.id == e.id && check.foes == e.foes && !check.menu && !check.cursor) {
            for (i = 0; i < 8; ++i)
                if (check.foes & (1u << i)) enemy_at(i)->current = 0;
        } else step = B_CANCEL;
    }
    InterlockedExchange(&battle_busy, skip.phase != 0);
    if (step == B_CANCEL || fresh)
        InterlockedExchange(&battle_cancelled, step == B_CANCEL ? (LONG)now : 0);
}
