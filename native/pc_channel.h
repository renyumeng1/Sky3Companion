// SPDX-License-Identifier: MIT
// Windows-only transport. The UI owns the lower control row and the BGRA
// tiles. All offsets are fixed, shared between the x86 game and the x64 UI.
#pragma once
#include <objbase.h>
#include <commctrl.h>
#include <imm.h>
#include <xinput.h>
#include <strsafe.h>

enum {
    PC_MAGIC = 0x33504353, PC_FRAME = 256, PC_BOOK = 16384, PC_PIXELS = 65536,
    PC_LARGE = 1920*1440*4, PC_BADGE = 320*128*4, PC_NOTE = 672*80*4,
    PC_SIZE = PC_PIXELS + 3*32 + PC_LARGE + PC_BADGE + PC_NOTE,
    PC_FOCUS = 1, PC_VIDEO = 2, PC_KEYBOARD = 4, PC_GAMEPAD = 8,
    PC_SLOT = 16, PC_MENU = 32, PC_WINDOW = 64, PC_NO_IME = 128
};
typedef struct {
    DWORD magic, pid, seq, flags, width, height, tick, buttons;
    DWORD presents, draws, atlases, poses, freezes, input_count, releases, reserved;
    DWORD alive, review, turbo, menu, until, growth, busy, request;
    DWORD reserved_ui[8];
} PcShared;
typedef char VerifyFrame[(sizeof(Frame) == 12288) ? 1 : -1];
typedef char VerifyControl[(sizeof(PcShared) == 128) ? 1 : -1];
static volatile PcShared *volatile pc;
static volatile LONG pc_input, pc_connected;
static volatile DWORD pc_pad, pc_pad_time;
static DWORD pc_resume_tick;
static const unsigned pc_offsets[3] = {
    PC_PIXELS, PC_PIXELS + 32 + PC_LARGE, PC_PIXELS + 64 + PC_LARGE + PC_BADGE
};

static BOOL pc_alive(void) {
    return pc && pc->alive && (GetTickCount() - pc->alive < 1200);
}

static HWND pc_game_window(void) {
    HWND w = *(HWND volatile *)(base + (0x9bd1fc - 0x400000));
    DWORD pid = 0;
    if (!w || !GetWindowThreadProcessId(w, &pid) || pid != GetCurrentProcessId()) return NULL;
    return w;
}

static BOOL pc_foreground(void) {
    HWND w = pc_game_window();
    return w && w == GetForegroundWindow() && !IsIconic(w);
}

// Keep very short taps visible for a few publisher ticks. The window timer
// and the review loop run on the game's UI thread. Never register global
// hotkeys or consume another window's key presses.
static const BYTE pc_shortcuts[] = {
    VK_TAB, 'T', VK_F5, VK_F9, 'H', VK_RETURN, VK_ESCAPE, VK_END,
    VK_UP, VK_DOWN, VK_LEFT, VK_RIGHT, VK_F7, VK_SPACE
};
static volatile DWORD pc_taps[ARRAYSIZE(pc_shortcuts)];
static HWND pc_key_window;
static HIMC pc_previous_ime;
static BOOL pc_ime_detached;

// This game has no text fields. Detach the context from its own window only.
// Never change the user's input language or open state in other programs.
static void pc_ime(HWND w, BOOL playing) {
    if (playing && !pc_ime_detached) {
        HIMC check;
        pc_previous_ime = ImmAssociateContext(w, NULL);
        check = ImmGetContext(w);
        if (check) {
            ImmReleaseContext(w, check);
            return;
        }
        pc_ime_detached = TRUE;
        InterlockedOr(&pc_input, PC_NO_IME);
    } else if (!playing && pc_ime_detached) {
        pc_ime_detached = FALSE;
        if (pc_previous_ime) ImmAssociateContext(w, pc_previous_ime);
        pc_previous_ime = NULL;
        InterlockedAnd(&pc_input, ~PC_NO_IME);
    }
}

static BOOL pc_modified(void) {
    return GetAsyncKeyState(VK_MENU) < 0 || GetAsyncKeyState(VK_CONTROL) < 0 ||
           GetAsyncKeyState(VK_LWIN) < 0 || GetAsyncKeyState(VK_RWIN) < 0;
}

static void pc_tap(WPARAM key, LPARAM details) {
    unsigned i;
    if ((details & (1L << 30)) || !pc_alive() || !pc_foreground() || pc_modified()) return;
    for (i = 0; i < ARRAYSIZE(pc_shortcuts); ++i)
        if (key == pc_shortcuts[i]) pc_taps[i] = GetTickCount() + 65;
}

static LRESULT CALLBACK pc_window_proc(HWND w, UINT msg, WPARAM key, LPARAM details,
                                      UINT_PTR id, DWORD_PTR data) {
    unsigned i;
    (void)data;
    if (w != pc_key_window) return DefSubclassProc(w, msg, key, details);
    if (msg == WM_SETFOCUS && pc_alive()) pc_ime(w, TRUE);
    if (msg == WM_KEYDOWN) pc_tap(key, details);
    if (msg == WM_KILLFOCUS || msg == WM_NCDESTROY) {
        pc_ime(w, FALSE);
        for (i = 0; i < ARRAYSIZE(pc_taps); ++i) pc_taps[i] = 0;
    }
    if (msg == WM_NCDESTROY) {
        RemoveWindowSubclass(w, pc_window_proc, id);
        pc_key_window = NULL;
        InterlockedAnd(&pc_input, ~PC_WINDOW);
    }
    return DefSubclassProc(w, msg, key, details);
}

// Filter only the device owned by this game.
typedef HRESULT (WINAPI *KeyboardState)(void *, DWORD, void *);
typedef struct { void **vt; } GameKeyboard;
static struct {
    void *rtti[2], *vt[32];
} pc_keyboard;
static KeyboardState pc_keys_original;
static GameKeyboard *pc_device;

static HRESULT WINAPI pc_keys(void *self, DWORD size, void *data) {
    static DWORD resumed;
    static BYTE held[256];
    HRESULT result = pc_keys_original(self, size, data);
    BYTE *keys = (BYTE *)data;
    const DWORD *binding;
    // DirectInput table slots for cancel, confirm, directions and turbo.
    static const unsigned action[] = {32, 10, 14, 7, 4, 5, 6};
    DWORD index = 0, code;
    if (size != 256 || data != base + (0x995268 - 0x400000) ||
        !pc_alive() || !pc_foreground()) return result;
    if (FAILED(result)) return result;
    // Consume only keys still down when closing the review. A held Escape
    // or Space must not open Camp or skip the next line on the first frame.
    if (resumed != pc_resume_tick) {
        resumed = pc_resume_tick;
        if (GetTickCount() - resumed < 160) memcpy(held, keys, sizeof(held));
        else ZeroMemory(held, sizeof(held));
    }
    for (code = 0; code < ARRAYSIZE(held); ++code) {
        held[code] &= keys[code];
        keys[code] &= (BYTE)~held[code];
    }
    if (pc->busy || pc->review) ZeroMemory(keys, 256);
    if (pc->busy && (LONG)(pc->until - GetTickCount()) > 0) {
        index = pc->menu;
        if (index >= ARRAYSIZE(action)) return result;
    }
    if (!index && (!pc->turbo || pc->busy || pc->review)) return result;
    binding = (const DWORD *)(base + (0x62b370 - 0x400000));
    code = binding[2 * action[index]];
    if (code && code < 256) {
        keys[code] = 0x80;
        if (index) ++pc->input_count;
    }
    return result;
}

// Only the game's own XInput import is filtered. Shoulder combinations are
// handled before the game maps them to camera movement or a menu action.
typedef DWORD (WINAPI *ReadPad)(DWORD, XINPUT_STATE *);
static ReadPad pc_pad_original;
static DWORD WINAPI pc_read_pad(DWORD slot, XINPUT_STATE *state) {
    DWORD result = pc_pad_original(slot, state);
    static DWORD shoulder_since[4];
    static DWORD resumed[4];
    static WORD held[4];
    static BOOL chord[4];
    WORD buttons;
    DWORD now;
    if (result != ERROR_SUCCESS || slot >= 4 || !state ||
        !pc_alive() || !pc_foreground()) return result;
    buttons = state->Gamepad.wButtons;
    now = GetTickCount();
    if (buttons || now - pc_pad_time > 65 || (LONG)slot == pc_connected) {
        pc_connected = (LONG)slot;
        pc_pad = buttons;
        pc_pad_time = now;
    }
    if (pc->review || pc->busy) {
        ZeroMemory(&state->Gamepad, sizeof(state->Gamepad));
        return result;
    }
    if (resumed[slot] != pc_resume_tick) {
        resumed[slot] = pc_resume_tick;
        held[slot] = now - pc_resume_tick < 160 ? buttons : 0;
    }
    held[slot] &= buttons;
    state->Gamepad.wButtons &= (WORD)~held[slot];
    if (buttons & XINPUT_GAMEPAD_RIGHT_SHOULDER) {
        const WORD paired = XINPUT_GAMEPAD_LEFT_SHOULDER | XINPUT_GAMEPAD_DPAD_UP |
                            XINPUT_GAMEPAD_BACK | XINPUT_GAMEPAD_START;
        if (!shoulder_since[slot]) shoulder_since[slot] = now;
        if (buttons & paired) chord[slot] = TRUE;
        if (chord[slot] || now - shoulder_since[slot] < 260)
            state->Gamepad.wButtons &= (WORD)~(paired | XINPUT_GAMEPAD_RIGHT_SHOULDER);
    } else {
        shoulder_since[slot] = 0;
        if (chord[slot]) {
            const WORD paired = XINPUT_GAMEPAD_DPAD_UP | XINPUT_GAMEPAD_BACK |
                                XINPUT_GAMEPAD_START | XINPUT_GAMEPAD_LEFT_SHOULDER;
            state->Gamepad.wButtons &= (WORD)~paired;
            if (!(buttons & paired)) chord[slot] = FALSE;
        }
    }
    return result;
}

static void pc_attach_input(void) {
    GameKeyboard *device = *(GameKeyboard **)(base + (0x992ee8 - 0x400000));
    HWND w = pc_game_window();
    if (w && !pc_key_window && GetWindowThreadProcessId(w, NULL) == GetCurrentThreadId() &&
        SetWindowSubclass(w, pc_window_proc, 1, 0)) {
        pc_key_window = w;
        InterlockedOr(&pc_input, PC_WINDOW);
    }
    if (w && w == pc_key_window) pc_ime(w, pc_alive() && pc_foreground());
    if (device && device != pc_device && device->vt && device->vt != pc_keyboard.vt) {
        void **vt = device->vt;
        MEMORY_BASIC_INFORMATION mem;
        if (VirtualQuery(vt, &mem, sizeof(mem)) && mem.State == MEM_COMMIT &&
            !(mem.Protect & (PAGE_GUARD | PAGE_NOACCESS)) &&
            (uintptr_t)vt >= (uintptr_t)mem.BaseAddress + sizeof(pc_keyboard.rtti) &&
            (uintptr_t)vt + sizeof(pc_keyboard.vt) <= (uintptr_t)mem.BaseAddress + mem.RegionSize) {
            memcpy(&pc_keyboard, vt - 2, sizeof(pc_keyboard));
            pc_keys_original = (KeyboardState)vt[9];
            pc_keyboard.vt[9] = (void *)pc_keys;
            if (InterlockedCompareExchangePointer((void *volatile *)&device->vt,
                    pc_keyboard.vt, vt) == vt) {
                pc_device = device;
                InterlockedOr(&pc_input, PC_KEYBOARD);
            }
        }
    }
    if (!pc_pad_original) {
        ReadPad *slot = (ReadPad *)(base + (0x5e331c - 0x400000));
        FARPROC original = GetProcAddress(GetModuleHandleW(L"xinput9_1_0.dll"), "XInputGetState");
        DWORD old, ignored;
        if (original && (void *)*slot == (void *)original &&
            VirtualProtect(slot, sizeof(*slot), PAGE_READWRITE, &old)) {
            pc_pad_original = *slot;
            if (InterlockedCompareExchangePointer((void *volatile *)slot,
                    (void *)pc_read_pad, (void *)pc_pad_original) == (void *)pc_pad_original)
                InterlockedOr(&pc_input, PC_GAMEPAD);
            VirtualProtect(slot, sizeof(*slot), old, &ignored);
        }
    }
}

static DWORD pc_buttons(void) {
    DWORD mask = 0, now = GetTickCount();
    unsigned i;
    if (in_review) {
        XINPUT_STATE state;
        if (XInputGetState((DWORD)pc_connected, &state) == ERROR_SUCCESS)
            mask = state.Gamepad.wButtons;
    } else if (GetTickCount() - pc_pad_time < 110) mask = pc_pad;
    // Only these fixed game bindings are queried, only while in the game.
    if (!pc_modified()) {
        for (i = 0; i < ARRAYSIZE(pc_shortcuts); ++i) {
            DWORD until = pc_taps[i];
            if (GetAsyncKeyState(pc_shortcuts[i]) < 0 || (until && until - now <= 65))
                mask |= 1UL << (16 + i);
        }
    }
    return mask;
}
