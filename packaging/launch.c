/* SPDX-License-Identifier: GPL-3.0-only */
#include <windows.h>
#include <wchar.h>
static WCHAR root[32768], exe[32768], cmd[32768];
int WINAPI wWinMain(HINSTANCE inst,HINSTANCE previous,PWSTR args,int mode) {
    DWORD len=GetModuleFileNameW(NULL,root,32768);
    WCHAR *last=wcsrchr(root,L'\\');
    if (!len || len>32000 || !last) return 1;
    *last=0;
    swprintf(exe,32768,L"%ls\\runtime\\pythonw.exe",root);
    swprintf(cmd,32768,L"\"%ls\" -B \"%ls\\app\\launch.pyw\"",exe,root);
    STARTUPINFOW start={0}; start.cb=sizeof(start);
    PROCESS_INFORMATION process={0};
    if(!CreateProcessW(exe,cmd,NULL,NULL,FALSE,CREATE_NO_WINDOW,NULL,root,&start,&process)){
        MessageBoxW(NULL,L"DRIFT could not start. Run the setup program again to repair the installation.",L"DRIFT Studio",MB_OK|MB_ICONERROR);
        return 1;
    }
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 0;
}
