// SPDX-License-Identifier: MIT
#include <assert.h>
#include <stdio.h>
#include "../native/reserve.h"

static GrowthBook book;

static void init(Roster *party) {
    unsigned i, lv;
    memset(party, 0, sizeof(*party));
    book.magic = S3_GROWTH_MAGIC;
    for (i = 0; i < 16; ++i) {
        Character *v = &party->people[i];
        party->team[i] = 255;
        party->gear[i][0] = 1361;
        party->gear[i][1] = 1550;
        v->level = 90;
        v->id = (uint16_t)i;
        v->exp = 81751;
        v->maximum = 10321;
        v->current = 6681;
        v->stat[0] = 635;
        for (lv = 90; lv <= 150; ++lv) {
            GrowthRow *g = &book.rows[i][lv - 90];
            g->level = (uint16_t)lv;
            g->hp = (uint16_t)(9216 + 192 * (lv - 90));
            g->stat[0] = (uint16_t)(575 + 10 * (lv - 90));
        }
    }
    party->team[0] = 0;
    party->people[0].level = 95;
    party->people[0].exp = 90250;
}

int main(void) {
    Roster party, original;
    Character *kevin = &party.people[8];
    unsigned i;
    init(&party);
    assert(valid_book(&book));
    book.rows[8][1].hp = 0;
    assert(!valid_book(&book));
    init(&party);
    original = party;
    assert(!catch_up(&party, &book, 1));
    assert(!memcmp(&party, &original, sizeof(party)));
    assert(catch_up(&party, &book, 257) == 256);
    assert(kevin->level == 95 && kevin->exp == 90250);
    assert(kevin->maximum == 11397 && kevin->current == 7757 && kevin->stat[0] == 685);
    original.people[8] = *kevin;
    assert(!memcmp(&party, &original, sizeof(party)));
    assert(!catch_up(&party, &book, 257));
    assert(!memcmp(&party, &original, sizeof(party)));
    init(&party);
    party.people[1].current = 0;
    party.people[2].level = 96;
    party.people[2].exp = 92160;
    party.gear[3][0] = 1000;
    party.people[4].current = 20000;
    party.people[5].stat[0] = 65535;
    party.people[6].exp = 0;
    party.team[1] = 7;
    original = party;
    assert(catch_up(&party, &book, 255) == 2);
    assert(!party.people[1].current && party.people[1].level == 95);
    original.people[1] = party.people[1];
    assert(!memcmp(&party, &original, sizeof(party)));
    for (i = 0; i < 16; ++i) {
        init(&party);
        party.team[0] = i;
        party.team[1] = i;
        assert(!catch_up(&party, &book, 65535));
        party.team[1] = 16;
        assert(!catch_up(&party, &book, 65535));
        party.team[1] = 255;
        party.people[i].id = 16;
        assert(!catch_up(&party, &book, 65535));
    }
    init(&party);
    party.team[1] = 3;
    party.people[3].level = 150;
    party.people[3].exp = 225000;
    assert(catch_up(&party, &book, 265) == 256);
    assert(kevin->level == 150 && kevin->exp == 225000);
    puts("PASS: reserve growth, HP, KO, gear, malformed data, active team, max level, idempotence");
    return 0;
}
