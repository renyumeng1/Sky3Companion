// SPDX-License-Identifier: MIT
// Exercise real native D3D9 without running the game or activating a window.
// Run tools\build.cmd windows first to compile the shader headers.
#define SKY3_WINDOWS
#include "../native/bridge.c"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

static void verify_ime(HWND w) {
    HIMC prior = ImmGetContext(w);
    HIMC after;
    if (prior) ImmReleaseContext(w, prior);
    pc_ime(w, TRUE);
    assert((pc_input & PC_NO_IME) && !ImmGetContext(w));
    pc_ime(w, FALSE);
    after = ImmGetContext(w);
    assert(!(pc_input & PC_NO_IME) && after == prior);
    if (after) ImmReleaseContext(w, after);
}

// Grancel draws the foliage and chains together as a pre-transformed,
// alpha-tested mesh. Compare the game's fixed-function colours to the
// projected mesh, including fractional fog and a hole in the texture.
static void verify_fog(SkyDevice *game,IDirect3DSurface9 *back,IDirect3DSurface9 *copy) {
    IDirect3DStateBlock9 *saved=NULL;
    IDirect3DTexture9 *tex=NULL;
    IDirect3DVertexBuffer9 *vb=NULL;
    IDirect3DIndexBuffer9 *ib=NULL;
    const DWORD fvf=D3DFVF_XYZRHW|D3DFVF_DIFFUSE|D3DFVF_SPECULAR|D3DFVF_TEX2;
    const DWORD colors[]={0xff286732,0x00ff00ff,0xff96734d,0xff286732};
    const WORD indices[]={0,1,2,3};
    struct {float x,y,z,rhw; DWORD diffuse,specular; float u,v,u2,v2;} quad[]={
        {0,0,.5f,1,0xffffffff,0xff000000,0,0,0,0},
        {640,0,.5f,1,0xffffffff,0xff000000,1,0,0,0},
        {0,400,.5f,1,0xffffffff,0,0,1,0,0},
        {640,400,.5f,1,0xffffffff,0,1,1,0,0}
    };
    D3DLOCKED_RECT rect;
    void *ptr;
    DWORD pixels[2][3][4],current;
    unsigned n,x,y,c;
    assert(SUCCEEDED(IDirect3DDevice9_CreateStateBlock(game,D3DSBT_ALL,&saved)));
    assert(SUCCEEDED(IDirect3DDevice9_CreateTexture(game,4,1,1,0,D3DFMT_A8R8G8B8,
                     D3DPOOL_MANAGED,&tex,NULL)));
    assert(SUCCEEDED(IDirect3DTexture9_LockRect(tex,0,&rect,NULL,0)));
    memcpy(rect.pBits,colors,sizeof(colors));
    assert(SUCCEEDED(IDirect3DTexture9_UnlockRect(tex,0)));
    assert(SUCCEEDED(IDirect3DDevice9_CreateVertexBuffer(game,sizeof(quad),0,fvf,
                     D3DPOOL_MANAGED,&vb,NULL)));
    assert(SUCCEEDED(IDirect3DVertexBuffer9_Lock(vb,0,0,&ptr,0)));
    memcpy(ptr,quad,sizeof(quad));
    assert(SUCCEEDED(IDirect3DVertexBuffer9_Unlock(vb)));
    assert(SUCCEEDED(IDirect3DDevice9_CreateIndexBuffer(game,sizeof(indices),0,D3DFMT_INDEX16,
                     D3DPOOL_MANAGED,&ib,NULL)));
    assert(SUCCEEDED(IDirect3DIndexBuffer9_Lock(ib,0,0,&ptr,0)));
    memcpy(ptr,indices,sizeof(indices));
    assert(SUCCEEDED(IDirect3DIndexBuffer9_Unlock(ib)));
    IDirect3DDevice9_SetStreamSource(game,0,vb,0,sizeof(quad[0]));
    IDirect3DDevice9_SetIndices(game,ib);
    IDirect3DDevice9_SetFVF(game,fvf);
    IDirect3DDevice9_SetTexture(game,0,(IDirect3DBaseTexture9*)tex);
    IDirect3DDevice9_SetRenderState(game,D3DRS_CULLMODE,D3DCULL_NONE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_ZENABLE,TRUE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_LIGHTING,FALSE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_ALPHATESTENABLE,TRUE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_ALPHAFUNC,D3DCMP_GREATER);
    IDirect3DDevice9_SetRenderState(game,D3DRS_ALPHAREF,127);
    IDirect3DDevice9_SetRenderState(game,D3DRS_FOGENABLE,TRUE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_FOGCOLOR,0x00a4b7ff);
    IDirect3DDevice9_SetRenderState(game,D3DRS_FOGTABLEMODE,D3DFOG_NONE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_FOGVERTEXMODE,D3DFOG_LINEAR);
    for(n=0;n<2;++n) {
        world_scale=1+(int)n;
        assert(SUCCEEDED(IDirect3DDevice9_BeginScene(game)));
        assert(SUCCEEDED(IDirect3DDevice9_Clear(game,0,NULL,D3DCLEAR_TARGET|D3DCLEAR_ZBUFFER,
                         0xff321807,1,0)));
        assert(SUCCEEDED(IDirect3DDevice9_DrawIndexedPrimitive(game,D3DPT_TRIANGLESTRIP,0,0,4,0,2)));
        assert(world.active==(int)n);
        assert(SUCCEEDED(IDirect3DDevice9_GetFVF(game,&current)) && current==fvf);
        assert(SUCCEEDED(IDirect3DDevice9_EndScene(game)));
        assert(SUCCEEDED(IDirect3DDevice9_GetRenderTargetData(game,back,copy)));
        assert(SUCCEEDED(IDirect3DSurface9_LockRect(copy,&rect,NULL,D3DLOCK_READONLY)));
        for(y=0;y<3;++y) {
            const DWORD *row=(const DWORD*)((BYTE *)rect.pBits+(20+180*y)*rect.Pitch);
            for(x=0;x<4;++x)pixels[n][y][x]=row[80+x*160]&0xffffff;
        }
        IDirect3DSurface9_UnlockRect(copy);
    }
    assert((pixels[0][0][0]&255)<80 && (pixels[0][2][0]&255)>220);
    assert(pixels[0][0][0]!=pixels[0][0][2]);
    for(y=0;y<3;++y) {
        assert(pixels[0][y][1]==0x321807);
        for(x=0;x<4;++x)for(c=0;c<24;c+=8)
            assert(abs((int)((pixels[0][y][x]>>c)&255)-(int)((pixels[1][y][x]>>c)&255))<=2);
    }
    assert(SUCCEEDED(IDirect3DStateBlock9_Apply(saved)));
    IDirect3DStateBlock9_Release(saved);
    IDirect3DIndexBuffer9_Release(ib);
    IDirect3DVertexBuffer9_Release(vb);
    IDirect3DTexture9_Release(tex);
    puts("D3D9: vertex fog and transparent cutouts match at 1x and 2x");
}

// Match the game: a power-of-two Z surface larger than the window, a single
// colour + depth clear, 3D actors, and a separate depth-disabled UI.
static void verify_world(SkyDevice *game) {
    IDirect3DSurface9 *depth=NULL,*back=NULL,*copy=NULL,*check=NULL;
    D3DLOCKED_RECT rect;
    D3DVIEWPORT9 view;
    D3DRECT partial={0,0,48,48};
    DWORD z=0,flags=D3DCLEAR_TARGET|D3DCLEAR_ZBUFFER;
    unsigned n;
    assert(game->lpVtbl->Clear==world_clear);
    assert(world.resolve && world.project && world.decl);
    assert(relief_shader[0] && relief_shader[1] && relief_shader[2]);
    assert(reconstruction==3 && contour_actors==1);
    assert(SUCCEEDED(IDirect3DDevice9_CreateDepthStencilSurface(game,1024,512,D3DFMT_D16,
        D3DMULTISAMPLE_NONE,0,FALSE,&depth,NULL)));
    assert(SUCCEEDED(IDirect3DDevice9_SetDepthStencilSurface(game,depth)));
    assert(SUCCEEDED(IDirect3DDevice9_GetBackBuffer(game,0,0,D3DBACKBUFFER_TYPE_MONO,&back)));
    assert(SUCCEEDED(IDirect3DDevice9_CreateOffscreenPlainSurface(game,640,400,D3DFMT_X8R8G8B8,
        D3DPOOL_SYSTEMMEM,&copy,NULL)));
    for(n=0;n<3;++n) {
        assert(SUCCEEDED(IDirect3DDevice9_BeginScene(game)));
        assert(SUCCEEDED(IDirect3DDevice9_SetRenderState(game,D3DRS_ZENABLE,TRUE)));
        assert(SUCCEEDED(IDirect3DDevice9_Clear(game,1,&partial,flags,0,1,0)));
        assert(!world.armed);
        world_scale=1;
        assert(SUCCEEDED(IDirect3DDevice9_Clear(game,0,NULL,flags,0,1,0)));
        assert(!world.armed);
        world_scale=2;
        intensity=strengths[0]=0;
        assert(SUCCEEDED(IDirect3DDevice9_Clear(game,0,NULL,flags,0,1,0)));
        assert(!world.armed);
        intensity=strengths[0]=100;
        assert(SUCCEEDED(IDirect3DDevice9_Clear(game,0,NULL,flags,0xff415772,1,0)));
        assert(world.armed);
        world_pass(game,0);
        assert(world.active && world.depth && world.image);
        assert(SUCCEEDED(IDirect3DDevice9_GetViewport(game,&view)));
        assert(view.Width==1280 && view.Height==800);
        // A different colour in the internal surface verifies the resolve
        // actually wrote the backbuffer and did not just leave the old clear.
        assert(SUCCEEDED(device_api->Clear(game,0,NULL,flags,0xffb34f76,1,0)));
        assert(SUCCEEDED(IDirect3DDevice9_SetRenderState(game,D3DRS_ZENABLE,FALSE)));
        world_pass(game,n!=1);
        assert(!world.active && !world.failed && !world.back && !world.old_depth);
        assert(SUCCEEDED(IDirect3DDevice9_GetViewport(game,&view)));
        assert(view.Width==640 && view.Height==400);
        assert(SUCCEEDED(IDirect3DDevice9_GetDepthStencilSurface(game,&check)) && check==depth);
        IDirect3DSurface9_Release(check);
        assert(SUCCEEDED(IDirect3DDevice9_GetRenderState(game,D3DRS_ZENABLE,&z)) && !z);
        assert(SUCCEEDED(IDirect3DDevice9_EndScene(game)));
        assert(SUCCEEDED(IDirect3DDevice9_GetRenderTargetData(game,back,copy)));
        assert(SUCCEEDED(IDirect3DSurface9_LockRect(copy,&rect,NULL,D3DLOCK_READONLY)));
        assert((*(DWORD*)((BYTE*)rect.pBits+rect.Pitch*200+320*4)&0xffffff)==0xb34f76);
        IDirect3DSurface9_UnlockRect(copy);
    }
    verify_fog(game,back,copy);
    IDirect3DSurface9_Release(back);
    IDirect3DSurface9_Release(copy);
    assert(SUCCEEDED(IDirect3DDevice9_SetDepthStencilSurface(game,NULL)));
    IDirect3DSurface9_Release(depth);
}

// Use a synthetic swatch with a one-texel stripe and deliberately dirty RGB
// under transparent pixels. Exercise the actual pixel shader and read back
// hardware results, including the fractional samples on the silhouette.
static void verify_actor(SkyDevice *game,SkyDevice *other) {
    IDirect3DStateBlock9 *saved=NULL;
    IDirect3DTexture9 *texture=NULL;
    IDirect3DSurface9 *back=NULL,*copy=NULL;
    IDirect3DPixelShader9 *ps=NULL;
    D3DLOCKED_RECT lock;
    DWORD sampler;
    ActorState state;
    float old[4]={.14f,.8f,.19f,.77f},after[4];
    unsigned x,y;
    struct {float x,y,z,rhw; DWORD color; float u,v;} quad[4]={
        {-.5f,-.5f,0,1,0xffffffff,0,0},{639.5f,-.5f,0,1,0xffffffff,1,0},
        {-.5f,399.5f,0,1,0xffffffff,0,1},{639.5f,399.5f,0,1,0xffffffff,1,1}
    };
    assert(actor_shader && actor_detail==100);
    assert(SUCCEEDED(IDirect3DDevice9_CreateStateBlock(game,D3DSBT_ALL,&saved)));
    assert(SUCCEEDED(IDirect3DDevice9_CreateTexture(game,256,256,1,0,D3DFMT_A4R4G4B4,
                   D3DPOOL_MANAGED,&texture,NULL)));
    assert(SUCCEEDED(IDirect3DTexture9_LockRect(texture,0,&lock,NULL,0)));
    for(y=0;y<256;++y) {
        WORD *row=(WORD*)((BYTE*)lock.pBits+y*lock.Pitch);
        for(x=0;x<256;++x)row[x]=(WORD)(x<64 || x>=192?0x0f0f:x==128?0xffff:0xf38c);
    }
    assert(SUCCEEDED(IDirect3DTexture9_UnlockRect(texture,0)));
    assert(SUCCEEDED(IDirect3DDevice9_SetTexture(game,0,(IDirect3DBaseTexture9*)texture)));
    assert(SUCCEEDED(IDirect3DDevice9_SetFVF(game,D3DFVF_XYZRHW|D3DFVF_DIFFUSE|D3DFVF_TEX1)));
    IDirect3DDevice9_SetRenderState(game,D3DRS_CULLMODE,D3DCULL_NONE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_LIGHTING,FALSE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_SPECULARENABLE,FALSE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_ZENABLE,FALSE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_ALPHABLENDENABLE,TRUE);
    IDirect3DDevice9_SetRenderState(game,D3DRS_SRCBLEND,D3DBLEND_SRCALPHA);
    IDirect3DDevice9_SetRenderState(game,D3DRS_DESTBLEND,D3DBLEND_INVSRCALPHA);
    IDirect3DDevice9_SetTextureStageState(game,0,D3DTSS_COLOROP,D3DTOP_MODULATE);
    IDirect3DDevice9_SetTextureStageState(game,0,D3DTSS_ALPHAOP,D3DTOP_MODULATE);
    IDirect3DDevice9_SetTextureStageState(game,1,D3DTSS_COLOROP,D3DTOP_DISABLE);
    IDirect3DDevice9_SetSamplerState(game,0,D3DSAMP_MINFILTER,D3DTEXF_LINEAR);
    IDirect3DDevice9_SetSamplerState(game,0,D3DSAMP_MAGFILTER,D3DTEXF_LINEAR);
    assert(SUCCEEDED(IDirect3DDevice9_SetPixelShaderConstantF(game,0,old,1)));
    assert(!actor_begin(other,texture,&state));
    actor_detail=0;
    assert(!actor_begin(game,texture,&state));
    actor_detail=100;
    IDirect3DDevice9_SetRenderState(game,D3DRS_FOGENABLE,TRUE);
    assert(!actor_begin(game,texture,&state));
    IDirect3DDevice9_SetRenderState(game,D3DRS_FOGENABLE,FALSE);
    assert(SUCCEEDED(IDirect3DDevice9_BeginScene(game)));
    assert(SUCCEEDED(IDirect3DDevice9_Clear(game,0,NULL,D3DCLEAR_TARGET,0,1,0)));
    assert(actor_begin(game,texture,&state));
    assert(SUCCEEDED(device_api->DrawPrimitiveUP(game,D3DPT_TRIANGLESTRIP,2,quad,sizeof(quad[0]))));
    actor_end(game,&state);
    assert(SUCCEEDED(IDirect3DDevice9_GetPixelShader(game,&ps)) && !ps);
    assert(SUCCEEDED(IDirect3DDevice9_GetPixelShaderConstantF(game,0,after,1)));
    assert(!memcmp(old,after,sizeof(old)));
    assert(SUCCEEDED(IDirect3DDevice9_GetSamplerState(game,0,D3DSAMP_MINFILTER,&sampler)));
    assert(sampler==D3DTEXF_LINEAR);
    assert(SUCCEEDED(IDirect3DDevice9_GetSamplerState(game,0,D3DSAMP_MAGFILTER,&sampler)));
    assert(sampler==D3DTEXF_LINEAR);
    assert(SUCCEEDED(IDirect3DDevice9_EndScene(game)));
    assert(SUCCEEDED(IDirect3DDevice9_GetBackBuffer(game,0,0,D3DBACKBUFFER_TYPE_MONO,&back)));
    assert(SUCCEEDED(IDirect3DDevice9_CreateOffscreenPlainSurface(game,640,400,D3DFMT_X8R8G8B8,
                   D3DPOOL_SYSTEMMEM,&copy,NULL)));
    assert(SUCCEEDED(IDirect3DDevice9_GetRenderTargetData(game,back,copy)));
    assert(SUCCEEDED(IDirect3DSurface9_LockRect(copy,&lock,NULL,D3DLOCK_READONLY)));
    {
        const DWORD *row=(const DWORD*)((BYTE*)lock.pBits+200*lock.Pitch);
        assert(!(row[90]&0xffffff) && !(row[550]&0xffffff));
        assert((row[200]&0xffffff)==0x3388cc && (row[400]&0xffffff)==0x3388cc);
        assert(((row[321]>>16)&255)>210);
        assert((row[159]&255)>0 && (row[159]&255)<(row[160]&255));
        assert((row[160]&255)<204 && ((row[159]>>16)&255)<((row[159]>>8)&255));
    }
    IDirect3DSurface9_UnlockRect(copy);
    IDirect3DSurface9_Release(copy);
    IDirect3DSurface9_Release(back);
    assert(SUCCEEDED(IDirect3DStateBlock9_Apply(saved)));
    IDirect3DStateBlock9_Release(saved);
    IDirect3DTexture9_Release(texture);
}

static void verify_4k(SkyDevice *game,D3DPRESENT_PARAMETERS params) {
    IDirect3DSurface9 *depth=NULL;
    D3DVIEWPORT9 vp={0};
    if (!GetEnvironmentVariableW(L"SKY3_TEST_4K",NULL,0)) return;
    params.BackBufferWidth=3840;
    params.BackBufferHeight=2160;
    assert(SUCCEEDED(IDirect3DDevice9_Reset(game,&params)));
    assert(SUCCEEDED(IDirect3DDevice9_CreateDepthStencilSurface(game,4096,4096,D3DFMT_D16,
        D3DMULTISAMPLE_NONE,0,FALSE,&depth,NULL)));
    assert(SUCCEEDED(IDirect3DDevice9_SetDepthStencilSurface(game,depth)));
    assert(SUCCEEDED(IDirect3DDevice9_BeginScene(game)));
    IDirect3DDevice9_SetRenderState(game,D3DRS_ZENABLE,TRUE);
    assert(SUCCEEDED(IDirect3DDevice9_Clear(game,0,NULL,D3DCLEAR_TARGET|D3DCLEAR_ZBUFFER,
                                            0xff402010,1,0)));
    world_pass(game,0);
    assert(world.active && SUCCEEDED(IDirect3DDevice9_GetViewport(game,&vp)));
    assert(vp.Width==7680 && vp.Height==4320);
    assert(SUCCEEDED(IDirect3DDevice9_EndScene(game)));
    assert(!world.active && !world.failed && SUCCEEDED(IDirect3DDevice9_GetViewport(game,&vp)));
    assert(vp.Width==3840 && vp.Height==2160);
    assert(SUCCEEDED(IDirect3DDevice9_SetDepthStencilSurface(game,NULL)));
    IDirect3DSurface9_Release(depth);
    puts("Windows: native 7680 x 4320 world resolved to 3840 x 2160");
}

int main(void) {
    HWND w = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, L"STATIC", L"Sky3 test",
        WS_OVERLAPPEDWINDOW, 0, 0, 640, 400, NULL, NULL, GetModuleHandleW(NULL), NULL);
    IDirect3D9 *api = Direct3DCreate9(D3D_SDK_VERSION);
    SkyDevice *game = NULL, *other = NULL;
    IDirect3DStateBlock9 *block = NULL;
    D3DPRESENT_PARAMETERS params = {0};
    D3DSURFACE_DESC desc = {0};
    PcTile tile = {2,306,306,5,8,1200,1,0};
    unsigned i;
    assert(api && w && !IsWindowVisible(w));
    verify_ime(w);
    params.BackBufferWidth = desc.Width = 640;
    params.BackBufferHeight = desc.Height = 400;
    params.Windowed = TRUE;
    params.SwapEffect = D3DSWAPEFFECT_DISCARD;
    params.hDeviceWindow = w;
    params.BackBufferFormat = D3DFMT_X8R8G8B8;
    assert(SUCCEEDED(IDirect3D9_CreateDevice(api, 0, D3DDEVTYPE_HAL, w,
        D3DCREATE_HARDWARE_VERTEXPROCESSING, &params, &game)));
    assert(SUCCEEDED(IDirect3D9_CreateDevice(api, 0, D3DDEVTYPE_HAL, w,
        D3DCREATE_HARDWARE_VERTEXPROCESSING, &params, &other)));
    base = calloc(1, 0x600000);
    pc = calloc(1, PC_SIZE);
    assert(base && pc);
    *(HWND *)(base + (0x9bd1fc - 0x400000)) = w;
    *(SkyDevice **)(base + (0x9919fc - 0x400000)) = game;
    *(SkyDevice **)(base + (0x9db8c8 - 0x400000)) = game;
    render_attach();
    assert(active_device == game && game->lpVtbl->Present == pc_present);
    assert(other->lpVtbl->Present != pc_present);
    assert(other->lpVtbl->Clear != world_clear);
    verify_world(game);
    verify_actor(game,other);
    // The native driver uses private entries beyond the public vtable here.
    assert(SUCCEEDED(IDirect3DDevice9_CreateStateBlock(game, D3DSBT_ALL, &block)));
    assert(SUCCEEDED(IDirect3DStateBlock9_Apply(block)));
    IDirect3DStateBlock9_Release(block);
    memcpy((BYTE *)pc + PC_PIXELS, &tile, sizeof(tile));
    memset((BYTE *)pc + PC_PIXELS + sizeof(tile), 255, tile.width * tile.height * 4);
    for (i = 0; i < 50; ++i) {
        assert(pc_draw(game, &desc));
        assert(SUCCEEDED(IDirect3DDevice9_Present(game, NULL, NULL, NULL, NULL)));
    }
    assert(pc->draws == 50 && pc->presents == 50);
    assert(SUCCEEDED(IDirect3DDevice9_Reset(game, &params)));
    assert(!world.image && !world.depth && !world.color);
    verify_world(game);
    verify_actor(game,other);
    assert(!pc_images[0].texture && game->lpVtbl->Present == pc_present);
    assert(pc_draw(game, &desc) && pc->draws == 51);
    tile.serial += 2;
    tile.width = 0;
    memcpy((BYTE *)pc + PC_PIXELS, &tile, sizeof(tile));
    assert(!pc_draw(game, &desc));
    pc_reset();
    verify_4k(game,params);
    world_reset();
    IDirect3DDevice9_Release(other);
    IDirect3DDevice9_Release(game);
    IDirect3D9_Release(api);
    DestroyWindow(w);
    free((void *)pc);
    free(base);
    puts("Windows: D3D9 actor shader, alpha, SSAA resolve, state, reset, isolated devices, IME passed");
    return 0;
}
