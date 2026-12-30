// SPDX-License-Identifier: MIT
#include <assert.h>
#include <stdio.h>
#include "../native/battle.h"

static Encounter field(void) {
    Encounter e = {0x2103c8, 107, 12, 0x3078004, 0xffff0005u, 0, 6, 7, 0, 1};
    return e;
}

static void protected_events(void) {
    BattleSkip b = {0};
    Encounter e = field();
    unsigned i;
    e.lock = 0;
    assert(battle_step(&b, &e, 1, 1) == B_NOP);
    e.lock = 12;
    e.id = 103;
    assert(battle_kind(&e) == B_STORY);
    assert(battle_step(&b, &e, 2, 1) == B_NOP);
    e.id = 999;
    assert(battle_kind(&e) == B_STORY);
    e = field();
    e.verified = 0;
    assert(battle_kind(&e) == B_STORY);
    e = field();
    e.dialogue = 1;
    assert(battle_kind(&e) == B_DIALOGUE);
    assert(battle_step(&b, &e, 5, 1) == B_NOP);
    e = field();
    e.menu = 0;
    assert(battle_kind(&e) == B_SUBMENU);
    assert(battle_step(&b, &e, 7, 1) == B_NOP);
    e = field();
    e.foes = 0;
    assert(battle_step(&b, &e, 8, 1) == B_NOP);
    assert(b.phase == B_IDLE);
    for (i = 0; i < 7; ++i) {
        e = field();
        assert(battle_step(&b, &e, 100, 1) == B_ACCEPT);
        switch (i) {
        case 0: ++e.scene; break;
        case 1: ++e.id; break;
        case 2: e.dialogue = 1; break;
        case 3: e.control = 0x3008005; break;
        case 4: e.foes = 0; break;
        case 5: e.verified = 0; break;
        case 6: e.lock = 0; break;
        }
        assert(battle_step(&b, &e, 130, 0) == B_CANCEL);
        assert(b.phase == B_IDLE);
    }
}

static void accepted_attack(void) {
    BattleSkip b = {0};
    Encounter e = field();
    e.control |= 32;
    assert(battle_step(&b, &e, 0, 1) == B_NOP);
    assert(b.phase == B_ARMED);
    e.control &= ~32u;
    e.cursor = 2;
    assert(battle_step(&b, &e, 200, 0) == B_UP);
    e.cursor = 1;
    assert(battle_step(&b, &e, 212, 0) == B_NOP);
    assert(battle_step(&b, &e, 315, 0) == B_UP);
    e.cursor = 0;
    assert(battle_step(&b, &e, 430, 0) == B_ACCEPT);
    e.control |= 32;
    e.menu = 9;  // command wheel sliding out
    assert(battle_step(&b, &e, 465, 0) == B_NOP);
    e.menu = 0;
    assert(battle_step(&b, &e, 880, 0) == B_NOP);
    e.control &= ~32u;
    assert(battle_step(&b, &e, 990, 0) == B_NOP);
    assert(battle_step(&b, &e, 1100, 0) == B_ACCEPT);
    assert(battle_step(&b, &e, 1110, 1) == B_NOP);
    e.control |= 32;
    assert(battle_step(&b, &e, 1125, 0) == B_FINISH);
    e.foes = 0;
    assert(battle_step(&b, &e, 1150, 1) == B_NOP);
    assert(b.phase == B_IDLE);
}

static void interruptions(void) {
    BattleSkip b = {0};
    Encounter e = field();
    e.control |= 32;
    assert(battle_step(&b, &e, 1, 1) == B_NOP);
    assert(battle_step(&b, &e, 15002, 0) == B_CANCEL);
    e = field();
    assert(battle_step(&b, &e, 0xfffffff0u, 1) == B_ACCEPT);
    e.menu = 0;
    assert(battle_step(&b, &e, 22, 0) == B_NOP);
    assert(battle_step(&b, &e, 122, 0) == B_ACCEPT);
    e.dialogue = 1;
    e.control |= 32;
    assert(battle_step(&b, &e, 152, 0) == B_CANCEL);
    e = field();
    assert(battle_step(&b, &e, 200, 0) == B_NOP);
    assert(battle_step(&b, &e, 250, 1) == B_ACCEPT);
    assert(battle_step(&b, &e, 2451, 0) == B_CANCEL);
}

int main(void) {
    protected_events();
    accepted_attack();
    interruptions();
    puts("Field encounters, action transitions and dialogue protection passed");
    return 0;
}
