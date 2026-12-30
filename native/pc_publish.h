// SPDX-License-Identifier: MIT
// The companion exits when the owning game process closes. A random local
// name avoids files, conflicting launches and stale state across sessions.
#pragma once
static HANDLE pc_launch(HANDLE *share) {
    WCHAR folder[MAX_PATH], exe[MAX_PATH], args[2 * MAX_PATH + 160];
    WCHAR guid[40], name[80];
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    GUID id;
    HANDLE mapping;
    PcShared *view;
    DWORD n = GetModuleFileNameW(NULL, folder, MAX_PATH);
    if (!n || n >= MAX_PATH || FAILED(CoCreateGuid(&id)) ||
        !StringFromGUID2(&id, guid, ARRAYSIZE(guid))) return NULL;
    while (n && folder[n - 1] != L'\\') --n;
    if (!n) return NULL;
    folder[n] = 0;
    if (FAILED(StringCchCatW(folder, MAX_PATH, L"data\\Sky3Companion")) ||
        FAILED(StringCchPrintfW(exe, MAX_PATH, L"%s\\pythonw.exe", folder)) ||
        FAILED(StringCchPrintfW(name, ARRAYSIZE(name), L"Local\\Sky3Companion-%s", guid)) ||
        FAILED(StringCchPrintfW(args, ARRAYSIZE(args),
            L"\"%s\" -I -B \"%s\\pc.py\" \"%s\" %lu", exe, folder, name, GetCurrentProcessId())))
        return NULL;
    mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, PC_SIZE, name);
    if (!mapping) return NULL;
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        CloseHandle(mapping);
        return NULL;
    }
    view = (PcShared *)MapViewOfFile(mapping, FILE_MAP_ALL_ACCESS, 0, 0, PC_SIZE);
    if (!view) {
        CloseHandle(mapping);
        return NULL;
    }
    view->pid = GetCurrentProcessId();
    view->magic = PC_MAGIC;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    if (!CreateProcessW(exe, args, NULL, NULL, FALSE, CREATE_NO_WINDOW,
                        NULL, folder, &si, &pi)) {
        UnmapViewOfFile(view);
        CloseHandle(mapping);
        return NULL;
    }
    CloseHandle(pi.hThread);
    // Keep the kernel object named until the child has opened its view.
    *share = mapping;
    InterlockedExchangePointer((void *volatile *)&pc, view);
    return pi.hProcess;
}

static DWORD WINAPI publish(void *unused) {
    HANDLE mapping = NULL;
    HANDLE child = pc_launch(&mapping);
    (void)unused;
    if (!child) return 0;
    for (;;) {
        DWORD focused = pc_foreground() ? PC_FOCUS : 0;
        if (pc->growth && !ready) {
            memcpy(&growth, (const BYTE *)pc + PC_BOOK, sizeof(growth));
            if (valid_book(&growth)) InterlockedExchange(&ready, 1);
        }
        pc->buttons = focused ? pc_buttons() : 0;
        pc->flags = focused | (active_device ? PC_VIDEO : 0) | (DWORD)pc_input |
                    (ready ? PC_SLOT : 0) | (in_review ? PC_MENU : 0);
        snapshot();
        InterlockedIncrement((volatile LONG *)&pc->seq);
        memcpy((BYTE *)pc + PC_FRAME, &frame, sizeof(frame));
        pc->tick = frame.tick;
        InterlockedIncrement((volatile LONG *)&pc->seq);
        if (WaitForSingleObject(child, focused ? 10 : 50) != WAIT_TIMEOUT) break;
    }
    pc->alive = 0;
    CloseHandle(child);
    CloseHandle(mapping);
    return 0;
}
