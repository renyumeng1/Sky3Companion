// SPDX-License-Identifier: MIT
// Rebuild immutable art before the game's fog, lighting and blending. All
// texture and device calls stay on the game's render thread. The source
// objects, including managed ones which the game updates in place, are
// never written to. Discard the cache on a device reset or setting change.
#pragma once
#include "../build/atlas_ps.h"
#include "../build/feature_ps.h"
#include "../build/detail_ps.h"
#include "../build/relief1_ps.h"
#include "../build/relief2_ps.h"
#include "../build/relief3_ps.h"

enum {
    ATLAS_COUNT = 128,
    ATLAS_BYTES = 176 * 1024 * 1024,
    ATLAS_WORK = 2 * 256 * 256,
    ATLAS_TTL = 180
};

typedef struct {
    IDirect3DTexture9 *source, *enhanced;
    BYTE *samples;
    unsigned width, height, pitch, cost;
    unsigned frame, used, mode, stable, warmup;
    DWORD u, v;
    int mips, failed;
} Atlas;

static Atlas atlases[ATLAS_COUNT];
static unsigned atlas_bytes, atlas_frame = 1;
static IDirect3DPixelShader9 *atlas_shader, *feature_shader, *detail_shader;
static IDirect3DPixelShader9 *relief_shader[3];
static IDirect3DTexture9 *drawing_layers[2];
static IDirect3DTexture9 *layers[2];
static unsigned layer_w, layer_h, reconstruction = 2;

static void drop_layer_buffers(void) {
    unsigned i;
    for (i=0; i<ARRAYSIZE(drawing_layers); ++i) {
        if (drawing_layers[i]) IDirect3DTexture9_Release(drawing_layers[i]);
        drawing_layers[i]=NULL;
    }
    for (i = 0; i < ARRAYSIZE(layers); ++i) {
        if (layers[i]) IDirect3DTexture9_Release(layers[i]);
        layers[i] = NULL;
    }
    layer_w = layer_h = 0;
}

static void discard_atlas(Atlas *a) {
    if (a->enhanced) IDirect3DTexture9_Release(a->enhanced);
    if (a->source) IDirect3DTexture9_Release(a->source);
    if (a->samples) HeapFree(GetProcessHeap(), 0, a->samples);
    atlas_bytes -= a->cost;
    memset(a, 0, sizeof(*a));
}

static void release_atlases(void) {
    unsigned i;
    for (i = 0; i < ATLAS_COUNT; ++i) discard_atlas(atlases + i);
    drop_layer_buffers();
}

static HRESULT WINAPI reset_graphics(SkyDevice *d, D3DPRESENT_PARAMETERS *p) {
    immediate_poses = 0;
    world_reset();
#ifdef SKY3_WINDOWS
    pc_reset();
#endif
    release_atlases();
    return device_api->Reset(d, p);
}

// Do not trust a texture handle to identify its contents. The engine
// can upload a different area into the same managed texture on transfer.
static int same_art(Atlas *a, int record) {
    D3DLOCKED_RECT rect;
    unsigned y;
    int match = 1;
    if (FAILED(IDirect3DTexture9_LockRect(a->source, 0, &rect, NULL,
                       D3DLOCK_READONLY | D3DLOCK_NO_DIRTY_UPDATE))) return 0;
    if (!rect.pBits || rect.Pitch < (int)a->pitch) match = 0;
    else if ((unsigned)rect.Pitch == a->pitch) {
        unsigned bytes = a->pitch * a->height;
        if (record) memcpy(a->samples, rect.pBits, bytes);
        else match = !memcmp(a->samples, rect.pBits, bytes);
    } else {
        for (y = 0; y < a->height; ++y) {
            const BYTE *source = (const BYTE *)rect.pBits + y * rect.Pitch;
            BYTE *copy = a->samples + y * a->pitch;
            if (record) memcpy(copy, source, a->pitch);
            else if (memcmp(copy, source, a->pitch)) {
                match = 0;
                break;
            }
        }
    }
    return SUCCEEDED(IDirect3DTexture9_UnlockRect(a->source, 0)) && match;
}

static Atlas *reserve_atlas(unsigned cost) {
    Atlas *empty = NULL, *cold;
    unsigned i;
    if (cost > ATLAS_BYTES) return NULL;
    do {
        cold = NULL;
        for (i = 0; i < ATLAS_COUNT; ++i) {
            Atlas *a = atlases + i;
            if (!a->source) empty = a;
            else if (atlas_frame - a->frame > 2 &&
                     (!cold || atlas_frame - a->frame > atlas_frame - cold->frame))
                cold = a;
        }
        if (empty && atlas_bytes + cost <= ATLAS_BYTES) return empty;
        if (!cold) return NULL;
        discard_atlas(cold);
    } while (1);
}

static IDirect3DTexture9 *atlas_lookup(SkyDevice *d, IDirect3DTexture9 *source,
                                       const D3DSURFACE_DESC *desc, unsigned mode) {
    unsigned i, pitch, cost, mips;
    DWORD u, v;
    Atlas *a;
    if (!atlas_shader || !reconstruction || desc->Pool != D3DPOOL_MANAGED ||
        desc->Usage || desc->Width < 8 || desc->Height < 8 ||
        desc->Width > 1024 || desc->Height > 1024) return NULL;
    switch (desc->Format) {
        case D3DFMT_A8R8G8B8: case D3DFMT_X8R8G8B8: pitch = 4 * desc->Width; break;
        case D3DFMT_A4R4G4B4: case D3DFMT_A1R5G5B5:
        case D3DFMT_R5G6B5: pitch = 2 * desc->Width; break;
        default: return NULL;
    }
    if (FAILED(device_api->GetSamplerState(d, 0, D3DSAMP_ADDRESSU, &u)) ||
        FAILED(device_api->GetSamplerState(d, 0, D3DSAMP_ADDRESSV, &v)) ||
        (u != D3DTADDRESS_CLAMP && u != D3DTADDRESS_WRAP) ||
        (v != D3DTADDRESS_CLAMP && v != D3DTADDRESS_WRAP)) return NULL;
    for (i = 0; i < ATLAS_COUNT; ++i) {
        a = atlases + i;
        if (a->source != source || a->mode != mode || a->u != u || a->v != v) continue;
        if (a->frame != atlas_frame || (!a->mips && a->width * a->height <= 256*256)) {
            if (!same_art(a, 0)) {
                // Animated surfaces can change every frame. Drop the stale
                // image immediately, but reuse the comparison buffer. Only
                // spend GPU time when the contents have settled again.
                if (a->enhanced) IDirect3DTexture9_Release(a->enhanced);
                a->enhanced = NULL;
                a->failed = 0;
                a->stable = 0;
                if (!same_art(a, 1)) {
                    discard_atlas(a);
                    return NULL;
                }
            } else if (a->frame != atlas_frame && a->stable < a->warmup) {
                ++a->stable;
            }
            if (a->frame != atlas_frame) a->used = 0;
            a->frame = atlas_frame;
        }
        a->used++;
        return a->enhanced;
    }
    // Charge for the actual output, optional mip chain, managed memory
    // and comparison copy. Do not evict a visible map for a one-shot effect.
    mips = IDirect3DTexture9_GetLevelCount(source) > 1;
    cost = (desc->Width * (mips ? 22 : 16) + pitch * 3) * desc->Height;
    a = reserve_atlas(cost);
    if (!a) return NULL;
    a->samples = HeapAlloc(GetProcessHeap(), 0, pitch * desc->Height);
    if (!a->samples) return NULL;
    a->source = source;
    IDirect3DTexture9_AddRef(source);
    a->width = desc->Width;
    a->height = desc->Height;
    a->pitch = pitch;
    a->mode = mode;
    a->u = u;
    a->v = v;
    a->frame = atlas_frame;
    a->used = 1;
    a->mips = mips;
    // A single animation can cycle dozens of different effect textures.
    // Let the live shader handle short-lived frames, reserving the more
    // expensive reconstruction for recurring art and persistent scenery.
    a->warmup = mode && !mips && desc->Format != D3DFMT_A1R5G5B5 ? 8 : 1;
    a->cost = cost;
    atlas_bytes += cost;
    if (!same_art(a, 1)) discard_atlas(a);
    return NULL;
}

static int prepare_layers(SkyDevice *d, unsigned w, unsigned h) {
    unsigned i;
    if (w == layer_w && h == layer_h) return 1;
    drop_layer_buffers();
    for (i = 0; i < ARRAYSIZE(layers); ++i) {
        if (FAILED(device_api->CreateTexture(d, w, h, 1, D3DUSAGE_RENDERTARGET,
                D3DFMT_A16B16G16R16F, D3DPOOL_DEFAULT, &layers[i], NULL))) {
            drop_layer_buffers();
            return 0;
        }
    }
    layer_w = w;
    layer_h = h;
    return 1;
}

static int draw_layer(SkyDevice *d, IDirect3DTexture9 *input, IDirect3DTexture9 *extra,
                      IDirect3DTexture9 *output, IDirect3DPixelShader9 *shader,
                      unsigned w, unsigned h) {
    IDirect3DSurface9 *rt = NULL;
    struct { float x, y, z, invw, u, v; } rect[4] = {
        {-0.5f, -0.5f, 0, 1, 0, 0}, {w-0.5f, -0.5f, 0, 1, 1, 0},
        {-0.5f, h-0.5f, 0, 1, 0, 1}, {w-0.5f, h-0.5f, 0, 1, 1, 1}
    };
    D3DVIEWPORT9 vp = {0, 0, w, h, 0.f, 1.f};
    HRESULT status;
    if (FAILED(device_api->SetTexture(d, 0, NULL)) ||
        FAILED(device_api->SetTexture(d, 1, NULL)) ||
        FAILED(IDirect3DTexture9_GetSurfaceLevel(output, 0, &rt))) return 0;
    status = device_api->SetRenderTarget(d, 0, rt);
    IDirect3DSurface9_Release(rt);
    return SUCCEEDED(status) && SUCCEEDED(device_api->SetViewport(d, &vp)) &&
           SUCCEEDED(device_api->SetTexture(d, 0, (IDirect3DBaseTexture9 *)input)) &&
           SUCCEEDED(device_api->SetTexture(d, 1, (IDirect3DBaseTexture9 *)extra)) &&
           SUCCEEDED(device_api->SetPixelShader(d, shader)) &&
           SUCCEEDED(device_api->DrawPrimitiveUP(d, D3DPT_TRIANGLESTRIP, 2, rect, sizeof(rect[0])));
}

// Select by the pixels just compared, never by a reused D3D object address.
// Variants share the same UV layout even when their material colours differ.
static unsigned art_layout(const Atlas *a) {
    if (reconstruction!=3 || a->mode || a->width!=256 || a->height!=256 ||
        a->pitch!=1024 || !a->samples || !a->mips) return 0;
    switch(art_key(a->samples,a->pitch*a->height)) {
        case 0x9892c7e7u:return 11; // deck strip
        case 0xf747983fu:return 12; // four-way junction
        case 0xd8be30d2u:return 13; // wall steel and raised treads
        case 0xcd0c1fe0u:return 14; // fittings
        case 0x47b8947du:return 21; // shared crates and barrels
        case 0xe8707b74u:return 31; // brass cabin
        case 0x9aac2dfbu:return 32; // blue cabin
        default:return 0;
    }
}

static int bake(SkyDevice *d, Atlas *a, IDirect3DTexture9 *out, unsigned factor, unsigned layout) {
    float params[] = {1.f/a->width, 1.f/a->height, strengths[a->mode]*0.01f,
                      reconstruction==3 ? 1.f : 0.f};
    static const float zero[36][4] = {0};
    int cnn = reconstruction == 2 && (!a->mode || a->width <= 256) &&
              a->width * a->height <= 512 * 512 && feature_shader && detail_shader &&
              prepare_layers(d, a->width, a->height);
    IDirect3DTexture9 *previous = a->source;
    unsigned i;
    if (FAILED(device_api->SetPixelShaderConstantF(d, 0, params, 1)) ||
        FAILED(device_api->SetSamplerState(d, 0, D3DSAMP_ADDRESSU, a->u)) ||
        FAILED(device_api->SetSamplerState(d, 0, D3DSAMP_ADDRESSV, a->v))) return 0;
    if (cnn) {
        for (i = 0; i < 4; ++i) {
            const float *pos = &s3_filter[i ? i * 2 - 1 : 0][0][0][0];
            const float *neg = i ? &s3_filter[i * 2][0][0][0] : &zero[0][0];
            if (FAILED(device_api->SetPixelShaderConstantF(d, 1, s3_bias[i], 1)) ||
                FAILED(device_api->SetPixelShaderConstantF(d, 2, pos, 36)) ||
                FAILED(device_api->SetPixelShaderConstantF(d, 38, neg, 36)) ||
                !draw_layer(d, previous, NULL, layers[i&1], feature_shader, a->width, a->height)) {
                cnn = 0;
                break;
            }
            previous = layers[i&1];
        }
    }
    if (layout && relief_shader[layout/10-1]) {
        IDirect3DTexture9 **layer=&drawing_layers[factor==4];
        unsigned side=256*factor;
        float stroke[]={ (float)(layout%10),sat(params[2]*.68f),1.f/factor,0.f };
        if (!*layer && FAILED(device_api->CreateTexture(d,side,side,1,D3DUSAGE_RENDERTARGET,
                 D3DFMT_A8R8G8B8,D3DPOOL_DEFAULT,layer,NULL))) *layer=NULL;
        if (*layer && draw_layer(d,a->source,NULL,*layer,atlas_shader,side,side) &&
            SUCCEEDED(device_api->SetPixelShaderConstantF(d,0,stroke,1)) &&
            draw_layer(d,*layer,NULL,out,relief_shader[layout/10-1],side,side)) return 1;
        if (FAILED(device_api->SetPixelShaderConstantF(d,0,params,1)))return 0;
    }
    return draw_layer(d, a->source, cnn ? previous : NULL, out,
                      cnn ? detail_shader : atlas_shader, factor * a->width, factor * a->height);
}

static int setup_bake(SkyDevice *d) {
    static const struct { D3DRENDERSTATETYPE key; DWORD value; } states[] = {
        {D3DRS_ZENABLE, FALSE}, {D3DRS_ZWRITEENABLE, FALSE},
        {D3DRS_STENCILENABLE, FALSE}, {D3DRS_ALPHATESTENABLE, FALSE},
        {D3DRS_ALPHABLENDENABLE, FALSE}, {D3DRS_FOGENABLE, FALSE},
        {D3DRS_LIGHTING, FALSE}, {D3DRS_SPECULARENABLE, FALSE},
        {D3DRS_DITHERENABLE, FALSE}, {D3DRS_CULLMODE, D3DCULL_NONE},
        {D3DRS_FILLMODE, D3DFILL_SOLID}, {D3DRS_COLORWRITEENABLE, 15},
        {D3DRS_SCISSORTESTENABLE, FALSE}, {D3DRS_SRGBWRITEENABLE, FALSE},
        {D3DRS_CLIPPLANEENABLE, 0}, {D3DRS_WRAP0, 0}, {D3DRS_MULTISAMPLEMASK, 0xffffffff}
    };
    unsigned i;
    if (FAILED(device_api->SetDepthStencilSurface(d, NULL)) ||
        FAILED(device_api->SetVertexShader(d, NULL)) ||
        FAILED(device_api->SetFVF(d, D3DFVF_XYZRHW | D3DFVF_TEX1))) return 0;
    for (i = 0; i < ARRAYSIZE(states); ++i) {
        if (FAILED(device_api->SetRenderState(d, states[i].key, states[i].value))) return 0;
    }
    for (i = 0; i < 2; ++i) {
        DWORD filter = i ? D3DTEXF_POINT : D3DTEXF_LINEAR;
        if (FAILED(device_api->SetSamplerState(d, i, D3DSAMP_MINFILTER, filter)) ||
            FAILED(device_api->SetSamplerState(d, i, D3DSAMP_MAGFILTER, filter)) ||
            FAILED(device_api->SetSamplerState(d, i, D3DSAMP_MIPFILTER, D3DTEXF_NONE)) ||
            FAILED(device_api->SetSamplerState(d, i, D3DSAMP_MAXMIPLEVEL, 0)) ||
            FAILED(device_api->SetSamplerState(d, i, D3DSAMP_SRGBTEXTURE, FALSE)) ||
            FAILED(device_api->SetSamplerState(d, i, D3DSAMP_MIPMAPLODBIAS, 0))) return 0;
    }
    return 1;
}

// One state capture per batch, never one per model. Restore the old render
// target and depth surface explicitly; they are not members of a D3DSBT_ALL
// state block. Applying the block last also restores stream 0 and viewport.
static void bake_batch(SkyDevice *d, Atlas **jobs, unsigned count) {
    IDirect3DSurface9 *rt = NULL, *depth = NULL, *additional = NULL;
    IDirect3DStateBlock9 *all = NULL;
    unsigned i;
    HRESULT status;
    if (SUCCEEDED(device_api->GetRenderTarget(d, 1, &additional)) && additional) {
        IDirect3DSurface9_Release(additional);
        return;
    }
    if (FAILED(device_api->GetRenderTarget(d, 0, &rt)) || !rt) return;
    status = device_api->GetDepthStencilSurface(d, &depth);
    if (FAILED(status) && status != D3DERR_NOTFOUND) goto done;
    if (FAILED(device_api->CreateStateBlock(d, D3DSBT_ALL, &all)) || !all) goto done;
    if (setup_bake(d)) {
        for (i = 0; i < count; ++i) {
            Atlas *a = jobs[i];
            IDirect3DTexture9 *dst = NULL;
            unsigned layout=art_layout(a);
            unsigned factor=2, old_cost=a->cost;
            unsigned cost=(a->width*(a->mips?22:16)+a->pitch*3)*a->height;
            if (layout || (reconstruction==3 && a->mode && a->width<=256 && a->height<=256)) {
                unsigned high=(a->width*(a->mips?86:64)+a->pitch*3)*a->height;
                if(atlas_bytes-old_cost+high<=ATLAS_BYTES) {
                    factor=4;
                    cost=high;
                }
            }
            DWORD usage = D3DUSAGE_RENDERTARGET | (a->mips ? D3DUSAGE_AUTOGENMIPMAP : 0);
            status = device_api->CreateTexture(d, a->width * factor, a->height * factor, a->mips ? 0 : 1,
                           usage, D3DFMT_A8R8G8B8, D3DPOOL_DEFAULT, &dst, NULL);
            if (status != D3D_OK || !dst || !bake(d, a, dst, factor, layout)) {
                if (dst) IDirect3DTexture9_Release(dst);
                a->failed = 1;
                continue;
            }
            a->enhanced = dst;
            atlas_bytes=atlas_bytes-old_cost+cost;
            a->cost=cost;
        }
    }
    device_api->SetRenderTarget(d, 0, rt);
    device_api->SetDepthStencilSurface(d, depth);
    IDirect3DStateBlock9_Apply(all);
    IDirect3DStateBlock9_Release(all);
    for (i = 0; i < count; ++i) {
        if (jobs[i]->enhanced && jobs[i]->mips)
            IDirect3DTexture9_GenerateMipSubLevels(jobs[i]->enhanced);
    }
done:
    if (depth) IDirect3DSurface9_Release(depth);
    IDirect3DSurface9_Release(rt);
}

#include "world_aa.h"

static HRESULT WINAPI end_graphics(SkyDevice *d) {
    Atlas *jobs[2];
    unsigned i, count = 0, pixels = 0;
    if (d == active_device) immediate_poses = 0;
    world_finish(d);
    if (atlas_bytes && d == active_device) {
        for (i = 0; i < ATLAS_COUNT; ++i) {
            Atlas *a = atlases + i;
            if (!a->source) continue;
            if (atlas_frame - a->frame > ATLAS_TTL) {
                discard_atlas(a);
                continue;
            }
            if (a->frame != atlas_frame || a->enhanced || a->failed ||
                a->stable < a->warmup) continue;
            if (!count || a->used > jobs[0]->used) {
                if (count) jobs[1] = jobs[0];
                jobs[0] = a;
            } else if (count == 1 || a->used > jobs[1]->used) {
                jobs[1] = a;
            }
            if (count < ARRAYSIZE(jobs)) ++count;
        }
        if (count) {
            for (i = 0; i < count; ++i) pixels += jobs[i]->width * jobs[i]->height;
            if (pixels > ATLAS_WORK) count = 1;
            bake_batch(d, jobs, count);
        }
        if (!atlas_bytes) drop_layer_buffers();
    }
    ++atlas_frame;
    return device_api->EndScene(d);
}
