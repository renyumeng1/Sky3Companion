// SPDX-License-Identifier: MIT
// Synthetic texture and text buffers only. The tests do not need a game.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <assert.h>
#include "../native/dialogue.h"
#include "../native/sprites.h"

static Filter scratch;
static uint16_t surface[S3_SIDE*S3_SIDE];

static void sprite(int left, int top, int width, int height, int scale) {
    Bounds area, tile;
    unsigned bytes, pitch, i, count = 0;
    int x, y;
    uint8_t *raw, *pixels;
    memset(surface, 0, sizeof(surface));
    for (y = top; y < top + height; ++y) {
        for (x = left; x < left + width; ++x) {
            surface[y * S3_SIDE + x] = 0xf5b9;
        }
    }
    assert(bounds(surface, &area) == width * height);
    assert(area.left == left && area.right == left + width);
    assert(area.top == top && area.bottom == top + height);
    tile = tile_area(area,scale);
    assert(tile.left >= 0 && tile.top >= 0);
    assert(tile.right <= S3_SIDE*scale && tile.bottom <= S3_SIDE*scale);
    pitch = 4 * (tile.right - tile.left);
    bytes = pitch * (tile.bottom - tile.top);
    raw = malloc(bytes + 128);
    assert(raw);
    memset(raw, 0xa5, bytes + 128);
    pixels = raw + 64;
    memset(pixels, 0, bytes);
    supersample(&scratch,surface,area,pixels,pitch,1.f,scale);
    for (i=0;i<64;++i) {
        assert(raw[i] == 0xa5 && pixels[bytes+i] == 0xa5);
    }
    for (i=3;i<bytes;i+=4) {
        if (pixels[i] >= 128) ++count;
    }
    assert(count >= (unsigned)(width*height*scale*scale*8/10));
    assert(count <= (unsigned)(width*height*scale*scale*12/10));
    free(raw);
}

static void printers(void) {
    Conversation log = {0};
    static const uint8_t name[64] = "Person";
    static const uint8_t text[] = {'A',7,0,'B',2,3,'C','D',2};
    uint8_t *host = calloc(1,0x2fd7000);
    uint8_t *a, *b;
    Dialogue *line;
    DWORD cur;
    assert(host);
    a = host + (0x321f41c-0x400000);
    b = host + (0x323bd4c-0x400000);
    memcpy(a,text,sizeof(text));
    memcpy(a+2048,name,sizeof(name));
    *(DWORD *)(a+2112) = 73;
    cur = (DWORD)(uintptr_t)a;
    *(DWORD *)(a-0x48) = cur+4;
    sample_printers(host,&log);
    line = &log.recent[1];
    assert(line->serial==1 && line->length==4 && line->text[4]==0);
    assert(!memcmp(line->text,text,4) && line->face==73);
    assert(!memcmp(line->speaker,name,sizeof(name)));
    *(DWORD *)(a-0x48) = cur+(DWORD)sizeof(text);
    sample_printers(host,&log);
    assert(log.next==1 && log.revision==2);
    assert(log.recent[2].text[7]=='D');
    memcpy(b,"other",5);
    *(DWORD *)(b-0x48) = (DWORD)(uintptr_t)b + 5;
    sample_printers(host,&log);
    sample_printers(host,&log);
    assert(log.next==2 && log.revision==3);
    assert(!memcmp(log.recent[3].text,"other",5));
    *(DWORD *)(a-0x48)=cur+2049;
    sample_printers(host,&log);
    assert(log.revision==3);
    *(DWORD *)(a-0x48)=cur+4;
    sample_printers(host,&log);
    assert(log.next==3 && log.recent[0].length==4 && log.recent[0].text[6]==0);
    free(host);
}

int main(void) {
    int scale;
    Bounds area;
    assert(!bounds(surface,&area));
    printers();
    for (scale=2;scale<=4;scale+=2) {
        sprite(0,0,9,17,scale);
        sprite(245,0,11,17,scale);
        sprite(0,247,25,9,scale);
        sprite(245,247,11,9,scale);
        sprite(120,104,42,90,scale);
        sprite(2,2,252,252,scale);
        sprite(0,0,256,256,scale);
    }
    puts("Sprite bounds, alpha coverage and dialogue printer regressions passed");
    return 0;
}
