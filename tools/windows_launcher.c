// Console entry point for the portable x64 distribution. Do not search PATH
// for either Python or the application. All paths passed to CPython are UTF-16.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdlib.h>
#include <wchar.h>

#define CAPACITY 32768
typedef int (__cdecl *python_main)(int, wchar_t **);

static int launch_error(void) {
    MessageBoxW(NULL,
        L"请完整解压 ZIP 到有写入权限的文件夹，保留 EXE 旁的 app 和 runtime 目录。\n"
        L"Extract the entire ZIP, including the app and runtime folders.",
        L"AI 资讯观察室", MB_ICONERROR | MB_OK);
    return 1;
}

int wmain(int argc, wchar_t **argv) {
    static wchar_t folder[CAPACITY], dll[CAPACITY], entry[CAPACITY];
    DWORD n = GetModuleFileNameW(NULL, folder, CAPACITY);
    if (!n || n > CAPACITY - 64) return launch_error();
    wchar_t *base = wcsrchr(folder, L'\\');
    if (!base) return launch_error();
    base[1] = 0;
    wcscat(wcscpy(dll, folder), L"runtime\\python314.dll");
    wcscat(wcscpy(entry, folder), L"app\\portable.py");
    if (GetFileAttributesW(entry) == INVALID_FILE_ATTRIBUTES) return launch_error();
    HMODULE python = LoadLibraryExW(dll, NULL,
            LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!python) return launch_error();
    python_main run = (python_main)GetProcAddress(python, "Py_Main");
    if (!run) return launch_error();
    wchar_t **args = calloc(argc + 7, sizeof *args);
    if (!args) return launch_error();
    int size = 0;
    args[size++] = argv[0];
    args[size++] = L"-I";
    args[size++] = L"-B";
    args[size++] = L"-X";
    args[size++] = L"utf8";
    args[size++] = entry;
    for (int i = 1; i < argc; ++i) args[size++] = argv[i];
    SetConsoleTitleW(L"AI 资讯观察室");
    int result = run(size, args);
    free(args);
    if (argc == 1 && result)
        MessageBoxW(NULL, L"看板未能启动，请查看启动窗口中的提示，再关闭此消息。",
                    L"AI 资讯观察室", MB_ICONERROR | MB_OK);
    return result;
}
