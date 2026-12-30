// A local ScriptHook test double. All game data and native results are synthetic.
#include <windows.h>
#include <cstdint>
#include <cstdio>

using Script = void (*)();
using Keyboard = void (*)(DWORD, WORD, BYTE, BOOL, BOOL, BOOL, BOOL);
static Script script;
static Keyboard keyboard;
static DWORD gameThread;
static void* gameFiber;
static int frames, calls, otherThread, otherFiber;
static uint64_t args[64], hash, result[6], global = 998;
static unsigned argc;

__declspec(dllexport) void scriptRegister(HMODULE, Script fn) { script = fn; }
__declspec(dllexport) void scriptUnregister(HMODULE) { script = nullptr; }
__declspec(dllexport) void keyboardHandlerRegister(Keyboard fn) { keyboard = fn; }
__declspec(dllexport) void keyboardHandlerUnregister(Keyboard) { keyboard = nullptr; }

extern "C" __declspec(dllexport) void RunScript()
{
    // This DLL has its own CRT. Preserve the order of callbacks and managed output on the pipe.
    if (!gameFiber) setvbuf(stdout, nullptr, _IONBF, 0);
    if (!script || !keyboard) {
        puts("ScriptHook registration failed. See RDR2Coop.Host.log.");
        ExitProcess(10);
    }
    void* current = GetCurrentFiber();
    if (gameFiber && (gameFiber == current || gameThread != GetCurrentThreadId())) ExitProcess(16);
    gameThread = GetCurrentThreadId();
    gameFiber = current;
    printf("callback frame=%d tid=%lu fiber=%p\n", frames, gameThread, gameFiber);
    if (!frames) puts("step Running Co-op's ScriptHook callback to load Probe.dll.");
    script();
    ExitProcess(11);
}

static VOID WINAPI Reload(void*) { RunScript(); }

static void Press(DWORD key)
{
    keyboard(key, 1, 0, FALSE, FALSE, FALSE, FALSE);
    keyboard(key, 1, 0, FALSE, FALSE, TRUE, TRUE);
}

__declspec(dllexport) void scriptWait(DWORD delay)
{
    if (delay != 0) {
        puts("The loader went idle. See RDR2Coop.Host.log.");
        ExitProcess(12);
    }
    if (GetCurrentThreadId() != gameThread || GetCurrentFiber() != gameFiber) ExitProcess(13);
    ++frames;
    if (frames == 1 || frames == 6 || frames == 11) Press(VK_F6);
    if (frames == 4) {
        puts("step Sending Insert to reload the script.");
        puts("Insert pressed");
        Press(VK_INSERT);
    }
    if (frames == 8) {
        // Simulate ScriptHook replacing the game's script fiber after loading a save.
        auto next = CreateFiber(0, Reload, nullptr);
        if (!next) ExitProcess(14);
        puts("step Switching to a new game fiber to simulate loading a save.");
        SwitchToFiber(next);
    }
    if (frames == 16) {
        printf("finished frames=%d natives=%d otherThread=%d otherFiber=%d\n",
               frames, calls, otherThread, otherFiber);
        ExitProcess(0);
    }
    Sleep(1);
}

__declspec(dllexport) void nativeInit(uint64_t id)
{
    hash = id;
    argc = 0;
}
__declspec(dllexport) void nativePush64(uint64_t value)
{
    if (argc >= 64) ExitProcess(15);
    args[argc++] = value;
}
__declspec(dllexport) uint64_t* nativeCall()
{
    ++calls;
    if (GetCurrentThreadId() != gameThread) ++otherThread;
    else if (GetCurrentFiber() != gameFiber) ++otherFiber;
    result[0] = 0;
    if (hash == 0xAC02 && argc == 2) result[0] = args[0] + args[1];
    if (hash == 0xAC04) return nullptr;
    if (hash == 0xAC05 && argc == 1) *reinterpret_cast<int*>(args[0]) = 902;
    return result;
}
__declspec(dllexport) uint64_t* getGlobalPtr(int index) { return index == 45 ? &global : nullptr; }
__declspec(dllexport) BYTE* getScriptHandleBaseAddress(int) { return nullptr; }
__declspec(dllexport) int worldGetAllPeds(int* out, int count)
{
    if (count < 1) return 0;
    out[0] = 7;
    return 1;
}
__declspec(dllexport) int worldGetAllVehicles(int*, int) { return 0; }
__declspec(dllexport) int worldGetAllObjects(int*, int) { return 0; }
__declspec(dllexport) int worldGetAllPickups(int*, int) { return 0; }
enum eGameVersion { Test = 16 };
__declspec(dllexport) eGameVersion getGameVersion() { return Test; }
