// SPDX-License-Identifier: MIT
// D3D9 access stays on the rendering thread. The worker sees only the
// copied, immutable samples of a sprite that was actually drawn.
#pragma once
#include "sprites.h"
#include "contours.h"

enum { UNUSED, QUEUED, RENDERING, READY, INVALID };
enum { POSE_LIMIT = 96, TEXTURE_LIMIT = 18 };
typedef struct {
    volatile LONG state;
    unsigned age, ticket, generation, scale, intensity, contours;
    uint16_t samples[S3_SIDE*S3_SIDE];
    Bounds tile;
    uint8_t *pixels;
    int pitch;
} Pose;

typedef struct {
    IDirect3DTexture9 *texture;
    unsigned ticket, age, size;
    RECT previous;
} Resident;

static Pose poses[POSE_LIMIT];
static Resident residents[TEXTURE_LIMIT];
static unsigned stamp, generation = 1, intensity = 100, scale = 4;
static unsigned contour_actors, immediate_poses;
static HANDLE pending;

static int prepare_pose(Pose *pose, Filter *filter) {
    int count, size, factor = pose->scale;
    Bounds box, tile;
    count = bounds(pose->samples,&box);
    if (count < 16 || (!pose->contours && count > 30000)) return 0;
    tile = tile_area(box,factor);
    if ((tile.right-tile.left)*(tile.bottom-tile.top) > 262144) {
        factor = 2;
        tile = tile_area(box,2);
    }
    pose->pitch = (tile.right-tile.left)*4;
    size = pose->pitch * (tile.bottom-tile.top);
    if (size <= 0 || size > 1024*1024) return 0;
    pose->pixels = HeapAlloc(GetProcessHeap(),HEAP_ZERO_MEMORY,size);
    if (!pose->pixels) return 0;
    pose->tile = tile;
    pose->scale = factor;
    if (pose->contours)
        trace_cel(pose->samples,box,pose->pixels,pose->pitch,pose->intensity*0.01f,factor);
    else
        supersample(filter,pose->samples,box,pose->pixels,pose->pitch,pose->intensity*0.01f,factor);
    if(pose->contours)cel_guard(pose->pixels,pose->pitch,tile.bottom-tile.top);
    return 1;
}

static DWORD WINAPI make_poses(void *unused) {
    static Filter filter;
    unsigned i;
    (void)unused;
    for (;;) {
        WaitForSingleObject(pending, INFINITE);
        for (i=0;i<POSE_LIMIT;++i) {
            Pose *p = poses+i;
            if (InterlockedCompareExchange(&p->state, RENDERING, QUEUED) != QUEUED) continue;
            InterlockedExchange(&p->state, prepare_pose(p,&filter) ? READY : INVALID);
        }
    }
}

static int start_filter(void) {
    HANDLE thread;
    if (pending) return 1;
    pending = CreateEventW(NULL,FALSE,FALSE,NULL);
    if (!pending) return 0;
    thread = CreateThread(NULL,0,make_poses,NULL,0,NULL);
    if (!thread) {
        CloseHandle(pending);
        pending = NULL;
        return 0;
    }
    CloseHandle(thread);
    return 1;
}

static void release_poses(void) {
    unsigned i;
    for (i=0; i<TEXTURE_LIMIT; ++i) {
        if (residents[i].texture) IDirect3DTexture9_Release(residents[i].texture);
    }
    memset(residents,0,sizeof(residents));
    for (i=0; i<POSE_LIMIT; ++i) {
        Pose *p = poses+i;
        LONG state = InterlockedCompareExchange(&p->state, UNUSED, QUEUED);
        if (state == RENDERING) continue;
        if (p->pixels) HeapFree(GetProcessHeap(),0,p->pixels);
        p->pixels = NULL;
        InterlockedExchange(&p->state, UNUSED);
    }
}

// Each original frame has a large clear border. Match a narrow central
// strip first, then require byte-for-byte equality to detect reused surfaces.
static Pose *lookup_pose(const uint16_t *data) {
    Pose *slot = NULL;
    unsigned i;
    ++stamp;
    for (i=0; i<POSE_LIMIT; ++i) {
        Pose *p = poses+i;
        LONG state = InterlockedCompareExchange(&p->state,UNUSED,UNUSED);
        if (state != UNUSED && p->generation == generation &&
            !memcmp(data+S3_SIDE*128+112,p->samples+S3_SIDE*128+112,64) &&
            !memcmp(data,p->samples,sizeof(p->samples))) {
            p->age = stamp;
            return state == READY ? p : NULL;
        }
        if (state == QUEUED || state == RENDERING) continue;
        if (!slot || !p->age || p->age < slot->age || p->generation != generation)
            slot = p;
    }
    if (slot) {
        if (slot->pixels) HeapFree(GetProcessHeap(),0,slot->pixels);
        slot->pixels = NULL;
        slot->ticket = slot->age = stamp;
        slot->generation = generation;
        slot->intensity = intensity;
        slot->scale = scale;
        slot->contours = contour_actors;
        memcpy(slot->samples,data,sizeof(slot->samples));
        // Resolve small cels on the very first draw. Deferring one frame each
        // time the actor turns made the original low-resolution edges flicker.
        // On map changes many actors arrive together. Bound render thread
        // work and let the existing background queue handle the rest.
        if(contour_actors && immediate_poses < 2) {
            Bounds area;
            int n=bounds(data,&area);
            if(n>=16 && n<=4200 && area.right-area.left<=80 && area.bottom-area.top<=112) {
                int ok=prepare_pose(slot,NULL);
                ++immediate_poses;
                InterlockedExchange(&slot->state,ok?READY:INVALID);
                return ok?slot:NULL;
            }
        }
        InterlockedExchange(&slot->state,QUEUED);
        SetEvent(pending);
    }
    return NULL;
}

static IDirect3DTexture9 *upload_pose(SkyDevice *d, const Pose *pose) {
    const unsigned side = S3_SIDE * pose->scale;
    Resident *slot = residents;
    RECT update;
    D3DLOCKED_RECT dest;
    unsigned i;
    int y;
    Bounds b = pose->tile;
    for (i=0; i<TEXTURE_LIMIT; ++i) {
        Resident *r = residents+i;
        if (r->ticket == pose->ticket && r->texture) {
            r->age = stamp;
            return r->texture;
        }
        if (r->age < slot->age) slot = r;
    }
    if (slot->texture && slot->size != side) {
        IDirect3DTexture9_Release(slot->texture);
        slot->texture = NULL;
    }
    if (!slot->texture) {
        if (FAILED(device_api->CreateTexture(d,side,side,1,0,D3DFMT_A8R8G8B8,
                                            D3DPOOL_MANAGED,&slot->texture,NULL))) return NULL;
        slot->size = side;
        SetRect(&slot->previous,0,0,(int)side,(int)side);
    }
    slot->ticket = 0;
    SetRect(&update,b.left,b.top,b.right,b.bottom);
    UnionRect(&update,&slot->previous,&update);
    if (FAILED(IDirect3DTexture9_LockRect(slot->texture,0,&dest,&update,0))) return NULL;
    for (y=update.top;y<update.bottom;++y) {
        uint8_t *row = (uint8_t *)dest.pBits + (y-update.top)*dest.Pitch;
        memset(row,0,(update.right-update.left)*4);
        if (y>=b.top && y<b.bottom)
            memcpy(row + (b.left-update.left)*4, pose->pixels + (y-b.top)*pose->pitch, pose->pitch);
    }
    if (FAILED(IDirect3DTexture9_UnlockRect(slot->texture,0))) return NULL;
    SetRect(&slot->previous,b.left,b.top,b.right,b.bottom);
    slot->ticket = pose->ticket;
    slot->age = stamp;
    return slot->texture;
}

static IDirect3DTexture9 *replacement(SkyDevice *d, IDirect3DTexture9 *source) {
    D3DLOCKED_RECT src;
    D3DSURFACE_DESC desc;
    Pose *pose = NULL;
    if (FAILED(IDirect3DTexture9_GetLevelDesc(source, 0, &desc)) ||
        desc.Width != S3_SIDE || desc.Height != S3_SIDE ||
        desc.Format != D3DFMT_A4R4G4B4 || desc.Pool != D3DPOOL_MANAGED ||
        desc.Usage != 0 || IDirect3DTexture9_GetLevelCount(source) != 1) return NULL;
    if (FAILED(IDirect3DTexture9_LockRect(source, 0, &src, NULL,
                         D3DLOCK_READONLY | D3DLOCK_NO_DIRTY_UPDATE))) return NULL;
    if (src.Pitch == S3_SIDE*2 && src.pBits) pose = lookup_pose(src.pBits);
    IDirect3DTexture9_UnlockRect(source,0);
    return pose ? upload_pose(d,pose) : NULL;
}
