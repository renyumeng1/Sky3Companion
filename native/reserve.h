// SPDX-License-Identifier: MIT
// Pure character progression rules, also built by tests/test_reserve.c.
#ifndef SKY3_RESERVE_H
#define SKY3_RESERVE_H
#include <stdint.h>
#include <string.h>

enum { S3_CHARACTERS = 16, S3_MIN_LV = 90, S3_MAX_LV = 150 };
#define S3_GROWTH_MAGIC 0x314c4b53u

typedef struct {
    uint16_t level, hp, unused, stat[8];
} GrowthRow;

typedef struct {
    uint32_t magic, seen;
    GrowthRow rows[S3_CHARACTERS][S3_MAX_LV - S3_MIN_LV + 1];
} GrowthBook;

typedef struct {
    uint16_t level, reserved;
    uint32_t maximum, current;
    uint16_t energy[4];
    uint32_t exp;
    uint16_t stat[8], other[8], id, tail;
} Character;

typedef struct {
    uint32_t team[S3_CHARACTERS];
    Character people[S3_CHARACTERS];
    uint16_t gear[S3_CHARACTERS][5];
} Roster;

typedef struct {
    uint32_t status, seen, active, serial, changed, target;
    uint16_t levels[S3_CHARACTERS];
} Progress;

typedef char VerifyCharacter[(sizeof(Character) == 60) ? 1 : -1];
typedef char VerifyBook[(sizeof(GrowthBook) == 21480) ? 1 : -1];
typedef char VerifyProgress[(sizeof(Progress) == 56) ? 1 : -1];

static int valid_book(const GrowthBook *book) {
    unsigned i, lv;
    if (book->magic != S3_GROWTH_MAGIC || book->seen > 65535) return 0;
    for (i = 0; i < S3_CHARACTERS; ++i) {
        unsigned last = 0;
        for (lv = S3_MIN_LV; lv <= S3_MAX_LV; ++lv) {
            const GrowthRow *v = &book->rows[i][lv - S3_MIN_LV];
            if (v->level != lv || v->hp < 1000 || v->hp < last) return 0;
            last = v->hp;
        }
    }
    return 1;
}

static int valid_level(const Character *v) {
    unsigned lv = v->level;
    return lv >= S3_MIN_LV && lv <= S3_MAX_LV && v->exp >= 10u * lv * lv &&
           (lv == S3_MAX_LV || v->exp < 10u * (lv + 1) * (lv + 1));
}

static uint32_t active_members(const Roster *party, unsigned *highest) {
    uint32_t mask = 0;
    unsigned i;
    *highest = 0;
    for (i = 0; i < S3_CHARACTERS; ++i) {
        uint32_t id = party->team[i];
        if (party->people[i].id != i) return 0;
        if (id == 255) continue;
        if (id >= S3_CHARACTERS || (mask & (1u << id)) || !valid_level(&party->people[id]))
            return 0;
        mask |= 1u << id;
        if (party->people[id].level > *highest) *highest = party->people[id].level;
    }
    return mask;
}

static int advance_character(Character *v, const GrowthBook *book, unsigned goal) {
    const GrowthRow *old, *next;
    unsigned j, percentage, maximum;
    uint16_t stats[8];
    if (!valid_level(v) || v->level >= goal || goal > S3_MAX_LV || v->id >= S3_CHARACTERS)
        return 0;
    old = &book->rows[v->id][v->level - S3_MIN_LV];
    next = &book->rows[v->id][goal - S3_MIN_LV];
    if (v->maximum < old->hp / 2u || v->maximum > 3u * old->hp || v->current > v->maximum)
        return 0;
    // Preserve lost HP including an equipped percentage bonus, and never revive.
    percentage = (100u * v->maximum + old->hp / 2u) / old->hp;
    maximum = old->hp * percentage / 100u == v->maximum
        ? next->hp * percentage / 100u : (v->maximum + next->hp - old->hp);
    if (maximum < v->maximum) return 0;
    for (j = 0; j < 8; ++j) {
        int adjusted = (int)v->stat[j] + next->stat[j] - old->stat[j];
        if (adjusted < 0 || adjusted > 65535) return 0;
        stats[j] = (uint16_t)adjusted;
    }
    if (v->current) v->current += maximum - v->maximum;
    v->maximum = maximum;
    v->exp = 10u * goal * goal;
    memcpy(v->stat, stats, sizeof(stats));
    v->level = (uint16_t)goal;
    return 1;
}

// Compute into a private copy first. Only the marked reserve
// character rows can be committed by the game thread.
static uint32_t catch_up(Roster *party, const GrowthBook *book, uint32_t known) {
    unsigned i, goal;
    uint32_t changed = 0, active = active_members(party, &goal);
    if (!active) return 0;
    for (i = 0; i < S3_CHARACTERS; ++i) {
        const uint16_t *gear = party->gear[i];
        if (!(known & ~active & (1u << i))) continue;
        if (!gear[0] || gear[0] == 1000 || gear[0] == 65535 || (!gear[1] && !gear[2]))
            continue;
        if (advance_character(&party->people[i], book, goal)) changed |= 1u << i;
    }
    return changed;
}

#endif
