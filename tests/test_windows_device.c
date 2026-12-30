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
    assert(!pc_images[0].texture && game->lpVtbl->Present == pc_present);
    assert(pc_draw(game, &desc) && pc->draws == 51);
    tile.serial += 2;
    tile.width = 0;
    memcpy((BYTE *)pc + PC_PIXELS, &tile, sizeof(tile));
    assert(!pc_draw(game, &desc));
    pc_reset();
    IDirect3DDevice9_Release(other);
    IDirect3DDevice9_Release(game);
    IDirect3D9_Release(api);
    DestroyWindow(w);
    free((void *)pc);
    free(base);
    puts("Windows: native D3D9, state, reset, isolated devices, IME restore passed");
    return 0;
}
