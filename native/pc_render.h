// SPDX-License-Identifier: MIT
// Compose the original Cairo panels inside the game's swap chain. There is
// no second window, global overlay, mouse hook or keyboard focus to manage.
#pragma once
typedef struct {
    DWORD serial, width, height, x, y, canvas, mode, unused;
} PcTile;
typedef struct {
    PcTile tile;
    IDirect3DTexture9 *texture;
} PcImage;
typedef struct {
    float x, y, z, rhw, u, v;
} PcVertex;
static PcImage pc_images[3];

static void pc_reset(void) {
    unsigned i;
    for (i = 0; i < ARRAYSIZE(pc_images); ++i) {
        if (pc_images[i].texture) IDirect3DTexture9_Release(pc_images[i].texture);
        ZeroMemory(&pc_images[i], sizeof(PcImage));
    }
}

// One producer publishes an even serial only after the pixels and rect are
// complete. Reject an oversized, interrupted or torn frame without blocking.
static int pc_upload(SkyDevice *d, unsigned i) {
    static const unsigned widths[] = {1920, 320, 672}, heights[] = {1440, 128, 80};
    const BYTE *start = (const BYTE *)pc + pc_offsets[i];
    const volatile DWORD *serial = (const volatile DWORD *)start;
    PcImage *image = pc_images + i;
    PcTile tile;
    D3DLOCKED_RECT lock;
    unsigned row;
    if (!*serial || (*serial & 1) || *serial == image->tile.serial)
        return image->texture && image->tile.width;
    MemoryBarrier();
    memcpy(&tile, start, sizeof(tile));
    if (tile.serial & 1) return 0;
    if (!tile.width || !tile.height) {
        image->tile = tile;
        return 0;
    }
    if (tile.width > widths[i] || tile.height > heights[i] ||
        tile.canvas < 1080 || tile.canvas > 1440 ||
        tile.x > 1920 - tile.width || tile.y > tile.canvas - tile.height ||
        tile.height > tile.canvas) return 0;
    if (!image->texture || tile.width != image->tile.width || tile.height != image->tile.height) {
        if (image->texture) IDirect3DTexture9_Release(image->texture);
        image->texture = NULL;
        if (FAILED(device_api->CreateTexture(d, tile.width, tile.height, 1, D3DUSAGE_DYNAMIC,
                D3DFMT_A8R8G8B8, D3DPOOL_DEFAULT, &image->texture, NULL))) return 0;
    }
    image->tile = tile;
    image->tile.serial = 0;
    if (FAILED(IDirect3DTexture9_LockRect(image->texture, 0, &lock, NULL, D3DLOCK_DISCARD)))
        return 0;
    for (row = 0; row < tile.height; ++row)
        memcpy((BYTE *)lock.pBits + row * lock.Pitch, start + sizeof(tile) + row * tile.width * 4,
               tile.width * 4);
    if (FAILED(IDirect3DTexture9_UnlockRect(image->texture, 0))) return 0;
    MemoryBarrier();
    if (*serial != tile.serial) return 0;
    image->tile.serial = tile.serial;
    return 1;
}

static int pc_draw(SkyDevice *d, const D3DSURFACE_DESC *desc) {
    IDirect3DStateBlock9 *state = NULL;
    D3DVIEWPORT9 viewport = {0,0,desc->Width,desc->Height,0,1};
    int shown[3], painted = 0;
    unsigned i;
    for (i = 0; i < ARRAYSIZE(shown); ++i) shown[i] = pc_upload(d, i);
    if (!(shown[0] || shown[1] || shown[2])) return 0;
    if (FAILED(device_api->CreateStateBlock(d, D3DSBT_ALL, &state))) return 0;
    if (FAILED(device_api->BeginScene(d))) {
        IDirect3DStateBlock9_Release(state);
        return 0;
    }
    device_api->SetViewport(d, &viewport);
    device_api->SetVertexShader(d, NULL);
    device_api->SetPixelShader(d, NULL);
    device_api->SetFVF(d, D3DFVF_XYZRHW | D3DFVF_TEX1);
    device_api->SetRenderState(d, D3DRS_ZENABLE, D3DZB_FALSE);
    device_api->SetRenderState(d, D3DRS_ZWRITEENABLE, FALSE);
    device_api->SetRenderState(d, D3DRS_CULLMODE, D3DCULL_NONE);
    device_api->SetRenderState(d, D3DRS_FILLMODE, D3DFILL_SOLID);
    device_api->SetRenderState(d, D3DRS_FOGENABLE, FALSE);
    device_api->SetRenderState(d, D3DRS_LIGHTING, FALSE);
    device_api->SetRenderState(d, D3DRS_STENCILENABLE, FALSE);
    device_api->SetRenderState(d, D3DRS_SCISSORTESTENABLE, FALSE);
    device_api->SetRenderState(d, D3DRS_ALPHATESTENABLE, FALSE);
    device_api->SetRenderState(d, D3DRS_ALPHABLENDENABLE, TRUE);
    device_api->SetRenderState(d, D3DRS_SEPARATEALPHABLENDENABLE, FALSE);
    device_api->SetRenderState(d, D3DRS_BLENDOP, D3DBLENDOP_ADD);
    device_api->SetRenderState(d, D3DRS_SRCBLEND, D3DBLEND_ONE);
    device_api->SetRenderState(d, D3DRS_DESTBLEND, D3DBLEND_INVSRCALPHA);
    device_api->SetRenderState(d, D3DRS_COLORWRITEENABLE, 15);
    device_api->SetRenderState(d, D3DRS_SRGBWRITEENABLE, FALSE);
    device_api->SetTextureStageState(d, 0, D3DTSS_COLOROP, D3DTOP_SELECTARG1);
    device_api->SetTextureStageState(d, 0, D3DTSS_ALPHAOP, D3DTOP_SELECTARG1);
    device_api->SetTextureStageState(d, 0, D3DTSS_COLORARG1, D3DTA_TEXTURE);
    device_api->SetTextureStageState(d, 0, D3DTSS_ALPHAARG1, D3DTA_TEXTURE);
    device_api->SetTextureStageState(d, 0, D3DTSS_TEXCOORDINDEX, 0);
    device_api->SetTextureStageState(d, 0, D3DTSS_TEXTURETRANSFORMFLAGS, D3DTTFF_DISABLE);
    device_api->SetTextureStageState(d, 1, D3DTSS_COLOROP, D3DTOP_DISABLE);
    device_api->SetTextureStageState(d, 1, D3DTSS_ALPHAOP, D3DTOP_DISABLE);
    device_api->SetSamplerState(d, 0, D3DSAMP_MINFILTER, D3DTEXF_LINEAR);
    device_api->SetSamplerState(d, 0, D3DSAMP_MAGFILTER, D3DTEXF_LINEAR);
    device_api->SetSamplerState(d, 0, D3DSAMP_MIPFILTER, D3DTEXF_NONE);
    device_api->SetSamplerState(d, 0, D3DSAMP_ADDRESSU, D3DTADDRESS_CLAMP);
    device_api->SetSamplerState(d, 0, D3DSAMP_ADDRESSV, D3DTADDRESS_CLAMP);
    device_api->SetSamplerState(d, 0, D3DSAMP_SRGBTEXTURE, FALSE);
    for (i = 0; i < ARRAYSIZE(shown); ++i) {
        PcImage *image = pc_images + i;
        PcTile *t = &image->tile;
        float s, x, y, a, b;
        PcVertex v[4];
        if (!shown[i] || !t->serial) continue;
        s = min((float)desc->Width / 1920.0f, (float)desc->Height / (float)t->canvas);
        x = ((float)desc->Width - s * 1920.0f) * 0.5f + (float)t->x * s - 0.5f;
        y = ((float)desc->Height - s * (float)t->canvas) * 0.5f + (float)t->y * s - 0.5f;
        a = x + s * (float)t->width;
        b = y + s * (float)t->height;
        v[0] = (PcVertex){x,y,0,1,0,0}; v[1] = (PcVertex){a,y,0,1,1,0};
        v[2] = (PcVertex){x,b,0,1,0,1}; v[3] = (PcVertex){a,b,0,1,1,1};
        if (SUCCEEDED(device_api->SetTexture(d, 0, (IDirect3DBaseTexture9 *)image->texture)) &&
            SUCCEEDED(device_api->DrawPrimitiveUP(d,D3DPT_TRIANGLESTRIP,2,v,sizeof(PcVertex)))) {
            ++pc->draws;
            painted = 1;
        }
    }
    device_api->EndScene(d);
    IDirect3DStateBlock9_Apply(state);
    IDirect3DStateBlock9_Release(state);
    return painted;
}

// Hold the current frame while reading the log, including during events.
// Keep the window responsive. Loss of focus, lost device, a closed window
// or a stopped UI always resumes the game and releases the temporary target.
static HRESULT WINAPI pc_present(SkyDevice *d, const RECT *src, const RECT *dst, HWND override,
                                 const RGNDATA *dirty) {
    IDirect3DSurface9 *back = NULL, *copy = NULL;
    D3DSURFACE_DESC desc;
    HRESULT result;
    MSG msg;
    unsigned i;
    if (pc) {
        ++pc->presents;
        if (pc->presents % 30 == 1) {
            DWORD a = 0, b = 0;
            for (i=0; i<ATLAS_COUNT; ++i) a += atlases[i].enhanced != NULL;
            for (i=0; i<POSE_LIMIT; ++i) b += poses[i].state == READY;
            pc->atlases = a;
            pc->poses = b;
        }
    }
    if (!pc_alive() || !pc_foreground() ||
        FAILED(device_api->GetBackBuffer(d, 0, 0, D3DBACKBUFFER_TYPE_MONO, &back)))
        return device_api->Present(d, src, dst, override, dirty);
    if (FAILED(IDirect3DSurface9_GetDesc(back, &desc))) {
        IDirect3DSurface9_Release(back);
        return device_api->Present(d, src, dst, override, dirty);
    }
    pc->width = desc.Width;
    pc->height = desc.Height;
    if (pc->review && SUCCEEDED(device_api->CreateRenderTarget(d, desc.Width, desc.Height,
            desc.Format, desc.MultiSampleType, desc.MultiSampleQuality, FALSE, &copy, NULL))) {
        if (FAILED(device_api->StretchRect(d, back, NULL, copy, NULL, D3DTEXF_NONE))) {
            IDirect3DSurface9_Release(copy);
            copy = NULL;
        } else {
            InterlockedExchange(&in_review, 1);
            ++pc->freezes;
        }
    }
    for (;;) {
        int shown = pc_draw(d, &desc);
        result = device_api->Present(d, src, dst, override, dirty);
        if (!copy || !shown || FAILED(result) || !pc_alive() || !pc->review || !pc_foreground())
            break;
        // Yield to window management without running game timers recursively.
        if (PeekMessageW(&msg, NULL, WM_CLOSE, WM_CLOSE, PM_NOREMOVE) ||
            PeekMessageW(&msg, NULL, WM_QUIT, WM_QUIT, PM_NOREMOVE)) break;
        while (PeekMessageW(&msg, NULL, WM_KEYFIRST, WM_KEYLAST, PM_REMOVE)) {
            if (msg.message == WM_QUIT) { PostQuitMessage((int)msg.wParam); break; }
            if (msg.message == WM_KEYDOWN && msg.hwnd == pc_game_window())
                pc_tap(msg.wParam, msg.lParam);
            if (msg.message == WM_SYSKEYDOWN && msg.wParam == VK_F4) {
                PostMessageW(msg.hwnd, WM_CLOSE, 0, 0);
                break;
            }
        }
        Sleep(16);
        if (!pc->review || !pc_alive() || !pc_foreground()) break;
        if (FAILED(device_api->StretchRect(d, copy, NULL, back, NULL, D3DTEXF_NONE))) break;
    }
    if (copy) {
        pc_resume_tick = GetTickCount();
        InterlockedExchange(&in_review, 0);
        IDirect3DSurface9_Release(copy);
        ++pc->releases;
    }
    IDirect3DSurface9_Release(back);
    return result;
}
