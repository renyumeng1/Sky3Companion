// SPDX-License-Identifier: MIT
// Runtime material replacement for the 2022 Steam DX9 character pass.
#pragma once
#define COBJMACROS
#include <d3d9.h>
#include "../build/scene_ps.h"
#include "../build/surface_ps.h"

typedef IDirect3DDevice9 SkyDevice;
static IDirect3DDevice9Vtbl *device_api;
static SkyDevice *active_device;
static struct {
    void *rtti[2];
    IDirect3DDevice9Vtbl methods;
    void *additional[40]; // Preserve the extended methods of the DX9 device.
} local_api;
#include "pose_cache.h"
static WCHAR preferences[MAX_PATH];
static IDirect3DPixelShader9 *materials[2];
static unsigned strengths[2] = {100,85};
#include "../build/actor_ps.h"
static IDirect3DPixelShader9 *actor_shader;
static unsigned actor_detail=100;
static void world_reset(void);
#ifdef SKY3_WINDOWS
static void pc_reset(void);
#endif
#include "atlas_cache.h"
#ifdef SKY3_WINDOWS
#include "pc_render.h"
#endif

static void configure_graphics(void) {
    static DWORD last;
    DWORD now = GetTickCount();
    unsigned value, multiplier, method, scenery = strengths[0], ui = strengths[1];
    if (last && now - last < 700) return;
    last = now;
    if (!preferences[0]) {
        unsigned n = GetModuleFileNameW(NULL, preferences, MAX_PATH);
        if (!n || n >= MAX_PATH) return;
        while (n && preferences[n-1] != L'\\') --n;
        if (!n || n + 38 >= MAX_PATH) {
            preferences[0] = 0;
            return;
        }
        lstrcpyW(preferences+n, L"data\\plugins\\Sky3Companion.ini");
    }
    value = GetPrivateProfileIntW(L"Graphics", L"Characters", 100, preferences);
    strengths[0] = GetPrivateProfileIntW(L"Graphics",L"Scenery",100,preferences);
    strengths[1] = GetPrivateProfileIntW(L"Graphics",L"Interface",85,preferences);
    if (strengths[0]>140) strengths[0] = 140;
    if (strengths[1]>100) strengths[1] = 100;
    method = GetPrivateProfileIntW(L"Graphics", L"Reconstruction", 3, preferences);
    actor_detail = GetPrivateProfileIntW(L"Graphics",L"CharacterDetail",100,preferences);
    if (actor_detail > 140) actor_detail = 140;
    world_scale = GetPrivateProfileIntW(L"Graphics",L"WorldScale",
                                       WORLD_SCALE_DEFAULT,preferences)==2 ? 2:1;
    if (method > 3) method = 2;
    if (scenery != strengths[0] || ui != strengths[1] || reconstruction != method) {
        reconstruction = method;
        release_atlases();
    }
    if (value > 160) value = 160;
    multiplier = GetPrivateProfileIntW(L"Graphics", L"Scale", 4, preferences);
    if (multiplier != 2) multiplier = 4;
    if (intensity != value || scale != multiplier || contour_actors != (unsigned)(method == 3)) {
        contour_actors = method == 3;
        scale = multiplier;
        intensity = value;
        ++generation;
        release_poses();
    }
}

static int actor_pass(SkyDevice *d) {
    IDirect3DVertexShader9 *vs = NULL;
    DWORD code[71], key = 0;
    UINT size = sizeof(code);
    HRESULT hr;
    unsigned i;
    if (FAILED(device_api->GetVertexShader(d, &vs)) || !vs) return 0;
    hr = IDirect3DVertexShader9_GetFunction(vs, code, &size);
    IDirect3DVertexShader9_Release(vs);
    if (FAILED(hr) || size != sizeof(code)) return 0;
    for (i = 0; i < ARRAYSIZE(code); ++i) key = key * 31 + code[i];
    return key == 0xc36412e2;
}

// A custom sampler must be equivalent to the *rest* of the original fixed
// function pipeline. Skip postprocessing, fog and complex material blends.
static int modulate(SkyDevice *d) {
    DWORD stage, op, a, b;
    if (FAILED(device_api->GetTextureStageState(d,1,D3DTSS_COLOROP,&stage)) ||
        stage!=D3DTOP_DISABLE) return 0;
    for (stage=0;stage<2;++stage) {
        if (FAILED(device_api->GetTextureStageState(d,0,stage ? D3DTSS_ALPHAOP:D3DTSS_COLOROP,&op)) ||
            op!=D3DTOP_MODULATE ||
            FAILED(device_api->GetTextureStageState(d,0,stage ? D3DTSS_ALPHAARG1:D3DTSS_COLORARG1,&a)) ||
            FAILED(device_api->GetTextureStageState(d,0,stage ? D3DTSS_ALPHAARG2:D3DTSS_COLORARG2,&b)) ||
            a!=D3DTA_TEXTURE || (b!=D3DTA_CURRENT && b!=D3DTA_DIFFUSE)) return 0;
    }
    return 1;
}

typedef struct {
    IDirect3DBaseTexture9 *original;
    float constants[4];
    int sampled;
} Material;

static void material(SkyDevice *d, unsigned mode, Material *saved) {
    IDirect3DPixelShader9 *previous = NULL;
    IDirect3DBaseTexture9 *texture = NULL;
    IDirect3DTexture9 *hd = NULL;
    D3DSURFACE_DESC desc = {0};
    DWORD fog, specular, fvf, filter_mode;
    float params[4];
    int simple;
    if (d != active_device || !strengths[mode]) return;
    if (FAILED(device_api->GetPixelShader(d, &previous))) return;
    if (previous) {
        IDirect3DPixelShader9_Release(previous);
        return;
    }
    if (FAILED(device_api->GetTexture(d, 0, &texture)) || !texture) return;
    if (IDirect3DBaseTexture9_GetType(texture) != D3DRTYPE_TEXTURE ||
        FAILED(IDirect3DTexture9_GetLevelDesc((IDirect3DTexture9 *)texture, 0, &desc)) ||
        desc.Width < 8 || desc.Height < 8 ||
        (desc.Usage & (D3DUSAGE_RENDERTARGET | D3DUSAGE_DEPTHSTENCIL)) ||
        FAILED(device_api->GetRenderState(d, D3DRS_FOGENABLE, &fog)) ||
        FAILED(device_api->GetSamplerState(d, 0, D3DSAMP_MAGFILTER, &filter_mode)) ||
        filter_mode < D3DTEXF_LINEAR) {
        IDirect3DBaseTexture9_Release(texture);
        return;
    }

    // Replace only the underlying diffuse map. The game still applies its
    // own filtering, lighting, fog and blend. Never sharpen a baked map twice.
    simple = mode && !fog && modulate(d);
    if (!mode || (!simple && desc.Format != D3DFMT_A8R8G8B8) ||
        (reconstruction == 3 && desc.Width >= 64 && desc.Height >= 64 &&
         desc.Width <= 512 && desc.Height <= 512 &&
         !(desc.Format == D3DFMT_A4R4G4B4 && desc.Width == 256 && desc.Height == 256)) ||
        (desc.Format == D3DFMT_A1R5G5B5 && desc.Width == 256 && desc.Height == 256))
        hd = atlas_lookup(d, (IDirect3DTexture9 *)texture, &desc, mode);
    if (hd && SUCCEEDED(device_api->SetTexture(d, 0, (IDirect3DBaseTexture9 *)hd))) {
        saved->original = texture;
        return;
    }
    IDirect3DBaseTexture9_Release(texture);
    if (!mode) simple = !fog && modulate(d);
    if (!simple || !materials[mode] ||
        FAILED(device_api->GetRenderState(d,D3DRS_SPECULARENABLE,&specular)) ||
        FAILED(device_api->GetFVF(d,&fvf)) ||
        FAILED(device_api->GetPixelShaderConstantF(d,0,saved->constants,1))) return;
    params[0] = 1.f/desc.Width;
    params[1] = 1.f/desc.Height;
    params[2] = strengths[mode]*0.01f;
    params[3] = specular && (!fvf || (fvf & D3DFVF_SPECULAR)) ? 1.f:0.f;
    if (FAILED(device_api->SetPixelShader(d,materials[mode]))) return;
    if (FAILED(device_api->SetPixelShaderConstantF(d,0,params,1))) {
        device_api->SetPixelShader(d,NULL);
        return;
    }
    saved->sampled = 1;
}

static void restore_material(SkyDevice *d, Material *saved) {
    if (saved->sampled) {
        device_api->SetPixelShader(d,NULL);
        device_api->SetPixelShaderConstantF(d,0,saved->constants,1);
    }
    if (saved->original) {
        device_api->SetTexture(d,0,saved->original);
        IDirect3DBaseTexture9_Release(saved->original);
    }
}

static HRESULT WINAPI scene_draw(SkyDevice *d,D3DPRIMITIVETYPE t, INT b,UINT i,
                                 UINT v,UINT j,UINT n) {
    Material saved = {0};
    float old[4];
    int projected;
    world_pass(d,0);
    projected=world_mesh(d,old);
    material(d, 0, &saved);
    HRESULT hr = device_api->DrawIndexedPrimitive(d,t,b,i,v,j,n);
    restore_material(d, &saved);
    if(projected)world_mesh_restore(d,old);
    return hr;
}

static HRESULT WINAPI overlay_draw(SkyDevice *d,D3DPRIMITIVETYPE t,UINT n,const void *v,UINT z) {
    Material saved = {0};
    world_pass(d,1);
    material(d, 1, &saved);
    HRESULT hr = device_api->DrawPrimitiveUP(d,t,n,v,z);
    restore_material(d, &saved);
    return hr;
}

static HRESULT WINAPI indexed_draw(SkyDevice *d,D3DPRIMITIVETYPE t,UINT m,UINT k,UINT n,
                                   const void *i,D3DFORMAT f,const void *v,UINT z) {
    Material saved = {0};
    world_pass(d,1);
    material(d, 1, &saved);
    HRESULT hr = device_api->DrawIndexedPrimitiveUP(d,t,m,k,n,i,f,v,z);
    restore_material(d, &saved);
    return hr;
}

// Only the original billboard shader and a single modulated A4R4G4B4 texture
// qualify. The existing pose path handles other materials, fog and old GPUs.
typedef struct {
    float constants[4];
    DWORD min_filter, mag_filter;
} ActorState;

static void actor_end(SkyDevice *d,const ActorState *s) {
    device_api->SetPixelShader(d,NULL);
    device_api->SetPixelShaderConstantF(d,0,s->constants,1);
    device_api->SetSamplerState(d,0,D3DSAMP_MINFILTER,s->min_filter);
    device_api->SetSamplerState(d,0,D3DSAMP_MAGFILTER,s->mag_filter);
}

static int actor_begin(SkyDevice *d,IDirect3DTexture9 *tex,ActorState *s) {
    IDirect3DPixelShader9 *ps=NULL;
    D3DSURFACE_DESC desc;
    DWORD fog, spec;
    float params[4];
    if(d!=active_device || !actor_detail || reconstruction!=3 || !actor_shader ||
       !intensity || scale!=4 ||
       FAILED(IDirect3DTexture9_GetLevelDesc(tex,0,&desc)) ||
       desc.Width!=S3_SIDE || desc.Height!=S3_SIDE || desc.Format!=D3DFMT_A4R4G4B4 ||
       desc.Pool!=D3DPOOL_MANAGED || desc.Usage || IDirect3DTexture9_GetLevelCount(tex)!=1 ||
       FAILED(device_api->GetPixelShader(d,&ps)))return 0;
    if(ps) {
        IDirect3DPixelShader9_Release(ps);
        return 0;
    }
    if(FAILED(device_api->GetRenderState(d,D3DRS_FOGENABLE,&fog)) || fog || !modulate(d) ||
       FAILED(device_api->GetRenderState(d,D3DRS_SPECULARENABLE,&spec)) ||
       FAILED(device_api->GetPixelShaderConstantF(d,0,s->constants,1)) ||
       FAILED(device_api->GetSamplerState(d,0,D3DSAMP_MINFILTER,&s->min_filter)) ||
       FAILED(device_api->GetSamplerState(d,0,D3DSAMP_MAGFILTER,&s->mag_filter)))return 0;
    params[0]=1.f/S3_SIDE;
    params[1]=cel_min(1.4f,(float)(actor_detail*intensity)*.0001f);
    params[2]=sat(params[1]);
    params[3]=spec?1.f:0.f;
    if(FAILED(device_api->SetSamplerState(d,0,D3DSAMP_MINFILTER,D3DTEXF_POINT)) ||
       FAILED(device_api->SetSamplerState(d,0,D3DSAMP_MAGFILTER,D3DTEXF_POINT)) ||
       FAILED(device_api->SetPixelShaderConstantF(d,0,params,1)) ||
       FAILED(device_api->SetPixelShader(d,actor_shader))) {
        actor_end(d,s);
        return 0;
    }
    return 1;
}

static HRESULT WINAPI character_draw(SkyDevice *d, D3DPRIMITIVETYPE primitive,
                                     UINT first, UINT count) {
    IDirect3DBaseTexture9 *original = NULL;
    IDirect3DTexture9 *hd = NULL;
    HRESULT hr;
    Material saved = {0};
    ActorState state;
    world_pass(d,0);
    if (intensity && d == active_device && primitive == D3DPT_TRIANGLESTRIP &&
        count == 2 && actor_pass(d) && SUCCEEDED(device_api->GetTexture(d, 0, &original)) &&
        original && IDirect3DBaseTexture9_GetType(original) == D3DRTYPE_TEXTURE) {
        if(actor_begin(d,(IDirect3DTexture9 *)original,&state)) {
            hr=device_api->DrawPrimitive(d,primitive,first,count);
            actor_end(d,&state);
            if(SUCCEEDED(hr)) {
                IDirect3DBaseTexture9_Release(original);
                return hr;
            }
        }
        hd = replacement(d, (IDirect3DTexture9 *)original);
    }
    if (hd && FAILED(device_api->SetTexture(d, 0, (IDirect3DBaseTexture9 *)hd))) hd = NULL;
    if (!hd) material(d, 1, &saved);
    hr = device_api->DrawPrimitive(d, primitive, first, count);
    restore_material(d, &saved);
    if (hd) device_api->SetTexture(d, 0, original);
    if (original) IDirect3DBaseTexture9_Release(original);
    return hr;
}

#ifdef SKY3_WINDOWS
// Native D3D9 can allocate a per-device table on the heap. Check where the
// implementation lives and which process owns its window, not the allocator.
static int pc_device_matches(SkyDevice *d) {
    MEMORY_BASIC_INFORMATION code;
    D3DDEVICE_CREATION_PARAMETERS params;
    DWORD pid = 0;
    HWND game = *(HWND volatile *)(base + (0x9bd1fc - 0x400000));
    if (!VirtualQuery((const void *)d->lpVtbl->GetDeviceCaps, &code, sizeof(code)) ||
        code.AllocationBase != GetModuleHandleW(L"d3d9.dll") ||
        FAILED(IDirect3DDevice9_GetCreationParameters(d, &params)) ||
        params.hFocusWindow != game || !game) return 0;
    return GetWindowThreadProcessId(game, &pid) && pid == GetCurrentProcessId();
}

static IDirect3DDevice9Vtbl pc_original;

// The Windows runtime keeps private dispatch slots next to the public
// interface. StateBlock::Apply uses some of them, so the native device must
// retain its table at the original address. Only touch the embedded table
// of this one device. Read-only shared tables always stay read-only.
static int pc_embedded_table(SkyDevice *d, const MEMORY_BASIC_INFORMATION *region) {
    MEMORY_BASIC_INFORMATION object;
    uintptr_t offset = (uintptr_t)d->lpVtbl - (uintptr_t)d;
    return region->Type == MEM_PRIVATE && region->Protect == PAGE_READWRITE &&
           offset >= sizeof(*d) && offset < 65536 &&
           VirtualQuery(d, &object, sizeof(object)) &&
           object.AllocationBase == region->AllocationBase;
}

static void pc_bind_device(SkyDevice *d) {
    IDirect3DDevice9Vtbl *table = d->lpVtbl;
    pc_original = *table;
    device_api = &pc_original;
#define PC_BIND(method) InterlockedExchangePointer((void *volatile *)&table->method, \
                                                  (void *)local_api.methods.method)
    PC_BIND(Reset);
    PC_BIND(Clear);
    PC_BIND(Present);
    PC_BIND(EndScene);
    PC_BIND(DrawPrimitive);
    PC_BIND(DrawIndexedPrimitive);
    PC_BIND(DrawPrimitiveUP);
    PC_BIND(DrawIndexedPrimitiveUP);
#undef PC_BIND
    active_device = d;
}
#endif

static void render_attach(void) {
    SkyDevice *d = *(SkyDevice **)(base + (0x9919fc - 0x400000));
    MEMORY_BASIC_INFORMATION region;
    D3DCAPS9 caps;
    if (!d || d != *(SkyDevice **)(base + (0x9db8c8 - 0x400000))) return;
    configure_graphics();
    if (active_device || !d->lpVtbl) return;
    if (!VirtualQuery(d->lpVtbl, &region, sizeof(region)) ||
        region.State != MEM_COMMIT || (region.Protect & (PAGE_NOACCESS | PAGE_GUARD)) ||
        (uintptr_t)d->lpVtbl < (uintptr_t)region.BaseAddress + sizeof(local_api.rtti) ||
        (uintptr_t)d->lpVtbl + sizeof(local_api) > (uintptr_t)region.BaseAddress + region.RegionSize)
        return;
#ifdef SKY3_WINDOWS
    if (!pc_device_matches(d)) return;
    if (!pc_embedded_table(d, &region) &&
        region.AllocationBase != GetModuleHandleW(L"d3d9.dll")) return;
#else
    if (region.AllocationBase != GetModuleHandleW(L"d3d9.dll")) return;
#endif
    if (FAILED(IDirect3DDevice9_GetDeviceCaps(d, &caps)) ||
        caps.MaxTextureWidth < S3_SIDE * 4 || caps.MaxTextureHeight < S3_SIDE * 4 ||
        IDirect3DDevice9_TestCooperativeLevel(d) != D3D_OK) return;
    // Preserve the original draw methods and all extended device calls.
    device_api = d->lpVtbl;
#ifdef SKY3_WINDOWS
    if (pc_embedded_table(d, &region)) local_api.methods = *device_api;
    else
#endif
    memcpy(&local_api, (const uint8_t *)device_api - sizeof(local_api.rtti), sizeof(local_api));
    if (!start_filter()) return;
    if (caps.PixelShaderVersion >= D3DPS_VERSION(3,0)) {
        world_init(d);
        device_api->CreatePixelShader(d,(const DWORD *)s3_actor_ps,&actor_shader);
        device_api->CreatePixelShader(d,(const DWORD *)s3_scene_ps,&materials[0]);
        device_api->CreatePixelShader(d,(const DWORD *)s3_surface_ps,&materials[1]);
        device_api->CreatePixelShader(d,(const DWORD *)s3_atlas_ps,&atlas_shader);
        device_api->CreatePixelShader(d,(const DWORD *)s3_feature_ps,&feature_shader);
        device_api->CreatePixelShader(d,(const DWORD *)s3_detail_ps,&detail_shader);
        device_api->CreatePixelShader(d,(const DWORD *)s3_relief1_ps,&relief_shader[0]);
        device_api->CreatePixelShader(d,(const DWORD *)s3_relief2_ps,&relief_shader[1]);
        device_api->CreatePixelShader(d,(const DWORD *)s3_relief3_ps,&relief_shader[2]);
    }
    local_api.methods.Reset = reset_graphics;
#ifdef SKY3_WINDOWS
    local_api.methods.Present = pc_present;
#endif
    local_api.methods.Clear = world_clear;
    local_api.methods.EndScene = end_graphics;
    local_api.methods.DrawPrimitive = character_draw;
    local_api.methods.DrawIndexedPrimitive = scene_draw;
    local_api.methods.DrawPrimitiveUP = overlay_draw;
    local_api.methods.DrawIndexedPrimitiveUP = indexed_draw;
#ifdef SKY3_WINDOWS
    if (pc_embedded_table(d, &region)) {
        pc_bind_device(d);
        return;
    }
#endif
    if (InterlockedCompareExchangePointer((void *volatile *)&d->lpVtbl,
            &local_api.methods, device_api) == device_api)
        active_device = d;
}
