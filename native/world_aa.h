// SPDX-License-Identifier: MIT
// DX9 field rendering only. Never resize the window, back buffer, UI,
// cutscene videos or other applications' devices.
#pragma once
#include "../build/world_ps.h"
#include "../build/project_vs.h"

typedef struct {
    IDirect3DTexture9 *image;
    IDirect3DSurface9 *color,*depth,*back,*old_depth;
    IDirect3DPixelShader9 *resolve;
    IDirect3DVertexShader9 *project;
    IDirect3DVertexDeclaration9 *decl;
    IDirect3DStateBlock9 *states;
    D3DVIEWPORT9 vp;
    RECT clip;
    D3DFORMAT zformat;
    UINT width,height;
    D3DCOLOR clear;
    float z;
    DWORD stencil,flags;
    int active,armed,failed;
} WorldAA;

static WorldAA world;
// A handheld may already run above panel resolution via Gamescope. Actor
// detail is independent of the optional fourfold increase in scene pixels.
#ifdef SKY3_WINDOWS
enum { WORLD_SCALE_DEFAULT = 2 };
#else
enum { WORLD_SCALE_DEFAULT = 1 };
#endif
static int world_scale=WORLD_SCALE_DEFAULT;

static void world_unbind(void) {
    if(world.back)IDirect3DSurface9_Release(world.back);
    if(world.old_depth)IDirect3DSurface9_Release(world.old_depth);
    if(world.states)IDirect3DStateBlock9_Release(world.states);
    world.back=world.old_depth=NULL;
    world.states=NULL;
    world.active=world.armed=0;
}

static void world_release(void) {
    if(world.color)IDirect3DSurface9_Release(world.color);
    if(world.depth)IDirect3DSurface9_Release(world.depth);
    if(world.image)IDirect3DTexture9_Release(world.image);
    world.color=world.depth=NULL;
    world.image=NULL;
    world.width=world.height=0;
}

static void world_reset(void) {
    world_unbind();
    world_release();
    world.failed=0;
}

static void world_init(SkyDevice *d) {
    static const D3DVERTEXELEMENT9 layout[]={
        {0,0,D3DDECLTYPE_FLOAT4,D3DDECLMETHOD_DEFAULT,D3DDECLUSAGE_POSITION,0},
        {0,16,D3DDECLTYPE_D3DCOLOR,D3DDECLMETHOD_DEFAULT,D3DDECLUSAGE_COLOR,0},
        {0,20,D3DDECLTYPE_D3DCOLOR,D3DDECLMETHOD_DEFAULT,D3DDECLUSAGE_COLOR,1},
        {0,24,D3DDECLTYPE_FLOAT2,D3DDECLMETHOD_DEFAULT,D3DDECLUSAGE_TEXCOORD,0},
        {0,32,D3DDECLTYPE_FLOAT2,D3DDECLMETHOD_DEFAULT,D3DDECLUSAGE_TEXCOORD,1},
        D3DDECL_END()
    };
    device_api->CreatePixelShader(d,(const DWORD*)s3_world_ps,&world.resolve);
    device_api->CreateVertexShader(d,(const DWORD*)s3_project_vs,&world.project);
    device_api->CreateVertexDeclaration(d,layout,&world.decl);
}

static int world_targets(SkyDevice *d,UINT w,UINT h,D3DFORMAT depth) {
    if(world.image && world.width==w && world.height==h && world.zformat==depth)return 1;
    world_release();
    if(FAILED(device_api->CreateTexture(d,2*w,2*h,1,D3DUSAGE_RENDERTARGET,
            D3DFMT_A8R8G8B8,D3DPOOL_DEFAULT,&world.image,NULL)) ||
       FAILED(IDirect3DTexture9_GetSurfaceLevel(world.image,0,&world.color)) ||
       FAILED(device_api->CreateDepthStencilSurface(d,2*w,2*h,depth,D3DMULTISAMPLE_NONE,0,
                                                     TRUE,&world.depth,NULL))) {
        world_release();
        world.failed=1;
        return 0;
    }
    world.width=w;world.height=h;world.zformat=depth;
    return 1;
}

static void world_restore(SkyDevice *d) {
    device_api->SetDepthStencilSurface(d,NULL);
    device_api->SetRenderTarget(d,0,world.back);
    device_api->SetDepthStencilSurface(d,world.old_depth);
    device_api->SetViewport(d,&world.vp);
    device_api->SetScissorRect(d,&world.clip);
}

static void world_begin(SkyDevice *d) {
    IDirect3DSurface9 *rt=NULL,*extra=NULL;
    D3DSURFACE_DESC color={0},depth={0};
    D3DVIEWPORT9 vp;
    DWORD scissor=0;
    // The effect is safe only on the main, full-size window surface.
    if(FAILED(device_api->GetBackBuffer(d,0,0,D3DBACKBUFFER_TYPE_MONO,&world.back)) ||
       !world.back || FAILED(device_api->GetRenderTarget(d,0,&rt)) || rt!=world.back ||
       FAILED(device_api->GetDepthStencilSurface(d,&world.old_depth)) || !world.old_depth ||
       (SUCCEEDED(device_api->GetRenderTarget(d,1,&extra)) && extra) ||
       FAILED(IDirect3DSurface9_GetDesc(world.back,&color)) ||
       FAILED(IDirect3DSurface9_GetDesc(world.old_depth,&depth)) ||
       color.MultiSampleType!=D3DMULTISAMPLE_NONE ||
       // Falcom allocates a power-of-two depth surface even in a 1440x900 window.
       color.Width>depth.Width || color.Height>depth.Height ||
       color.Width<320 || color.Height<200 || color.Width>3840 || color.Height>2160 ||
       color.Width*color.Height>8294400 ||
       FAILED(device_api->GetViewport(d,&world.vp)) ||
       world.vp.X || world.vp.Y || world.vp.Width!=color.Width || world.vp.Height!=color.Height ||
       FAILED(device_api->GetScissorRect(d,&world.clip)) ||
       FAILED(device_api->GetRenderState(d,D3DRS_SCISSORTESTENABLE,&scissor)) || scissor ||
       !world_targets(d,color.Width,color.Height,depth.Format) ||
       FAILED(device_api->CreateStateBlock(d,D3DSBT_ALL,&world.states)))goto skip;
    vp=world.vp;vp.Width*=2;vp.Height*=2;
    if(FAILED(device_api->SetDepthStencilSurface(d,NULL)) ||
       FAILED(device_api->SetRenderTarget(d,0,world.color)) ||
       FAILED(device_api->SetDepthStencilSurface(d,world.depth)) ||
       FAILED(device_api->SetViewport(d,&vp)) ||
       FAILED(device_api->Clear(d,0,NULL,world.flags,world.clear,world.z,world.stencil))) {
        world_restore(d);
        world.failed=1;
        goto skip;
    }
    world.active=1;
skip:
    if(!world.active)world_unbind();
    if(rt)IDirect3DSurface9_Release(rt);
    if(extra)IDirect3DSurface9_Release(extra);
}

static void world_finish(SkyDevice *d) {
    HRESULT result=E_FAIL;
    if(d!=active_device)return;
    world.armed=0;
    if(!world.active)return;
    world.active=0;
    world_restore(d);
    if(SUCCEEDED(IDirect3DStateBlock9_Capture(world.states))) {
        float w=(float)world.width,h=(float)world.height;
        float params[]={1.f/w,1.f/h,0,0};
        struct {float x,y,z,rhw,u,v;} quad[4]={
            {-.5f,-.5f,0,1,0,0},{w-.5f,-.5f,0,1,1,0},
            {-.5f,h-.5f,0,1,0,1},{w-.5f,h-.5f,0,1,1,1}
        };
        if(setup_bake(d) &&
           SUCCEEDED(device_api->SetSamplerState(d,0,D3DSAMP_ADDRESSU,D3DTADDRESS_CLAMP)) &&
           SUCCEEDED(device_api->SetSamplerState(d,0,D3DSAMP_ADDRESSV,D3DTADDRESS_CLAMP)) &&
           SUCCEEDED(device_api->SetTexture(d,0,(IDirect3DBaseTexture9 *)world.image)) &&
           SUCCEEDED(device_api->SetPixelShader(d,world.resolve)) &&
           SUCCEEDED(device_api->SetPixelShaderConstantF(d,0,params,1))) {
            result=device_api->DrawPrimitiveUP(d,D3DPT_TRIANGLESTRIP,2,quad,sizeof(quad[0]));
        }
        device_api->SetDepthStencilSurface(d,world.old_depth);
        IDirect3DStateBlock9_Apply(world.states);
    }
    if(FAILED(result)) {
        device_api->StretchRect(d,world.color,NULL,world.back,NULL,D3DTEXF_LINEAR);
        world.failed=1;
    }
    world_unbind();
}

static HRESULT WINAPI world_clear(SkyDevice *d,DWORD n,const D3DRECT *r,DWORD flags,
                                   D3DCOLOR color,float z,DWORD stencil) {
    HRESULT hr;
    if(d==active_device)world_finish(d);
    hr=device_api->Clear(d,n,r,flags,color,z,stencil);
    if(d==active_device && world_scale==2 && reconstruction==3 &&
       (intensity || strengths[0]) && !world.failed &&
       world.resolve && world.project && world.decl && SUCCEEDED(hr) &&
       (flags&(D3DCLEAR_TARGET|D3DCLEAR_ZBUFFER))==(D3DCLEAR_TARGET|D3DCLEAR_ZBUFFER)) {
        if(n) {
            D3DVIEWPORT9 bounds;
            if(n!=1 || !r || r->x1 || r->y1 || FAILED(device_api->GetViewport(d,&bounds)) ||
               r->x2!=(LONG)bounds.Width || r->y2!=(LONG)bounds.Height)return hr;
        }
        world.armed=1;
        world.flags=flags;world.clear=color;world.z=z;world.stencil=stencil;
    }
    return hr;
}

// Flip back to the real backbuffer before the interface, including text,
// minimap, log overlay and screen transitions. The resolve is never fed
// back as the input to a subsequent frame.
static void world_pass(SkyDevice *d,int up) {
    DWORD z=0;
    if(d!=active_device || (!world.armed && !world.active))return;
    if(FAILED(device_api->GetRenderState(d,D3DRS_ZENABLE,&z)) || !z) {
        world_finish(d);
        return;
    }
    if(world.armed) {
        world.armed=0;
        if(!up)world_begin(d);
    }
}

static int world_mesh(SkyDevice *d,float *old) {
    DWORD fvf=0;
    IDirect3DVertexShader9 *prior=NULL;
    float params[4];
    if(d!=active_device || !world.active || FAILED(device_api->GetFVF(d,&fvf)) || fvf!=0x2c4)return 0;
    if(FAILED(device_api->GetVertexShader(d,&prior)))return 0;
    if(prior) {
        IDirect3DVertexShader9_Release(prior);
        return 0;
    }
    params[0]=2.f/world.width;params[1]=-2.f/world.height;params[2]=params[3]=0;
    if(FAILED(device_api->GetVertexShaderConstantF(d,0,old,1)))return 0;
    if(SUCCEEDED(device_api->SetVertexDeclaration(d,world.decl)) &&
       SUCCEEDED(device_api->SetVertexShader(d,world.project)) &&
       SUCCEEDED(device_api->SetVertexShaderConstantF(d,0,params,1)))return 1;
    device_api->SetVertexShader(d,NULL);
    device_api->SetFVF(d,0x2c4);
    return 0;
}
static void world_mesh_restore(SkyDevice *d,const float *old) {
    device_api->SetVertexShaderConstantF(d,0,old,1);
    device_api->SetVertexShader(d,NULL);
    device_api->SetFVF(d,0x2c4);
}
