// SPDX-License-Identifier: MIT
// This is the keyboard device created by the game. It never sends a key
// to the OS, a different window or a second running game.
#pragma once
// Filter only the device owned by this game.
typedef HRESULT (WINAPI *KeyboardState)(void *, DWORD, void *);
typedef struct { void **vt; } GameKeyboard;
static struct {
    void *rtti[2], *vt[32];
} pc_keyboard;
static KeyboardState pc_keys_original;
static GameKeyboard *pc_device;
static void **pc_keyboard_original;

// A DirectInput wrapper can use the device's original method table as
// its lookup key on Release. Restore it before game window teardown.
static void pc_detach_keyboard(void) {
    GameKeyboard *device = *(GameKeyboard **)(base + (0x992ee8 - 0x400000));
    if (device && device == pc_device && pc_keyboard_original) {
        InterlockedCompareExchangePointer((void *volatile *)&device->vt,
                                          pc_keyboard_original, pc_keyboard.vt);
    }
    pc_device = NULL;
}


static int attach_keyboard(KeyboardState filter) {
    GameKeyboard *device = *(GameKeyboard **)(base + (0x992ee8 - 0x400000));
    if (device && device != pc_device && device->vt && device->vt != pc_keyboard.vt) {
        void **vt = device->vt;
        MEMORY_BASIC_INFORMATION mem;
        if (VirtualQuery(vt, &mem, sizeof(mem)) && mem.State == MEM_COMMIT &&
            !(mem.Protect & (PAGE_GUARD | PAGE_NOACCESS)) &&
            (uintptr_t)vt >= (uintptr_t)mem.BaseAddress + sizeof(pc_keyboard.rtti) &&
            (uintptr_t)vt + sizeof(pc_keyboard.vt) <= (uintptr_t)mem.BaseAddress + mem.RegionSize) {
            memcpy(&pc_keyboard, vt - 2, sizeof(pc_keyboard));
            pc_keys_original = (KeyboardState)vt[9];
            pc_keyboard.vt[9] = (void *)filter;
            if (InterlockedCompareExchangePointer((void *volatile *)&device->vt,
                    pc_keyboard.vt, vt) == vt) {
                pc_device = device;
                pc_keyboard_original = vt;
            }
        }
    }
    return device && device == pc_device;
}
