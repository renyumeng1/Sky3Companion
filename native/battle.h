// SPDX-License-Identifier: MIT
// A request is scoped to one normal field encounter. No save, event flag,
// party data or global victory state is part of this state machine.
#pragma once
#include <stdint.h>

enum {
    B_NONE, B_STORY, B_DIALOGUE, B_WAIT, B_READY, B_SUBMENU, B_END,
    B_WORKING, B_CANCELLED
};
enum { B_IDLE, B_ARMED, B_SCROLL, B_CHOOSE, B_TARGET, B_ACTION };
enum { B_NOP, B_UP, B_ACCEPT, B_FINISH, B_CANCEL };

typedef struct {
    uint32_t scene, id, lock, control, menu, cursor, count, foes;
    int dialogue, verified;
} Encounter;

typedef struct {
    uint32_t scene, id, since, changed, cursor, steps, phase;
} BattleSkip;

// Formation numbers from field monster rows of the supported 3rd release.
// Scripted Battle() calls are never inferred from a range, HP or a map name.
// Unrecognised formations, even those with a standard command menu, stay manual.
static int normal_formation(uint32_t id) {
    static const uint16_t field[] = {
        102,107,108,109,110,200,203,210,212,213,215,216,217,221,222,223,
        230,231,232,233,300,301,302,303,304,308,309,310,311,312,400,401,
        402,406,407,408,409,412,413,414,500,501,502,503,504,505,506,520,
        521,523,524,525,526,600,601,603,604,605,606,620,621,622,624,625,
        626,628,629,630,632,633,634,640,641,642,643,644,650,651,652,653,
        654,655,656,657,660,661,662,665,694,695,696,697,698,700,701,702,
        703,704,705,706,707,708,709,724,725,726,727,728,729,730,800,801,
        802,803,804,805,806,934,935,936,937,938,945,946,947,948,949
    };
    unsigned i;
    for (i = 0; i < sizeof(field) / sizeof(field[0]); ++i)
        if (id == field[i]) return 1;
    return 0;
}

static int battle_kind(const Encounter *e) {
    if (!(e->control & 0x40000)) return B_NONE;
    if (!e->verified || (e->scene >> 16) != 0x21 || e->lock != 12 ||
        (e->control & 0x78084) != 0x78004 || !normal_formation(e->id))
        return B_STORY;
    if (e->dialogue) return B_DIALOGUE;
    if (!e->foes) return B_END;
    if (e->control & 0x20) return B_WAIT;
    if (e->menu != 0xffff0005u || e->count != 6 || e->cursor >= e->count)
        return B_SUBMENU;
    return B_READY;
}

static int battle_stop(BattleSkip *b) {
    b->phase = B_IDLE;
    return B_CANCEL;
}

// Run only when the game asks for its own input. Press a key for one poll,
// then wait for the expected menu change. Nothing is pressed on result pages.
static int battle_step(BattleSkip *b, const Encounter *e, uint32_t now, int request) {
    int kind = battle_kind(e);
    if (b->phase == B_IDLE) {
        if (!request || (kind != B_READY && kind != B_WAIT)) return B_NOP;
        b->scene = e->scene;
        b->id = e->id;
        b->steps = 0;
        b->since = b->changed = now;
        b->phase = B_ARMED;
    }
    if (e->scene != b->scene || e->id != b->id || now - b->since > 15000 ||
        (kind != B_READY && kind != B_WAIT && kind != B_SUBMENU))
        return battle_stop(b);
    switch (b->phase) {
    case B_SCROLL:
        if (kind != B_READY || now - b->changed > 800) return battle_stop(b);
        if (e->cursor == b->cursor || now - b->changed < 105) return B_NOP;
        b->phase = B_ARMED;
        break;
    case B_CHOOSE:
        if (now - b->changed > 2200 || e->cursor) return battle_stop(b);
        if (kind == B_READY || kind == B_WAIT) return B_NOP;
        if (e->menu != 0) return battle_stop(b);
        b->changed = now;
        b->phase = B_TARGET;
        return B_NOP;
    case B_TARGET:
        if (kind != B_SUBMENU || e->menu || e->cursor || now - b->changed > 800)
            return battle_stop(b);
        if (now - b->changed < 85) return B_NOP;
        b->changed = now;
        b->phase = B_ACTION;
        return B_ACCEPT;
    case B_ACTION:
        if (now - b->changed > 600 || e->menu || e->cursor) return battle_stop(b);
        if (kind != B_WAIT) return B_NOP;
        b->phase = B_IDLE;
        return B_FINISH;
    default: break;
    }
    if (kind == B_WAIT) return B_NOP;
    if (kind != B_READY) return battle_stop(b);
    b->changed = now;
    if (e->cursor) {
        if (++b->steps >= e->count) return battle_stop(b);
        b->cursor = e->cursor;
        b->phase = B_SCROLL;
        return B_UP;
    }
    b->phase = B_CHOOSE;
    return B_ACCEPT;
}
