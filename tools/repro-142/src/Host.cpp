#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <cstdio>
#include <cstdint>

extern "C" __declspec(dllimport) void RunScript();
static constexpr unsigned reserveMiB = 16;
static void* reservedFiber;
static volatile LONG sawException;

// Sample the first C++ or CLR exception. The process exit code is recorded separately.
static LONG CALLBACK Observe(EXCEPTION_POINTERS* event)
{
    DWORD code = event->ExceptionRecord->ExceptionCode;
    if ((code == 0xe06d7363 || code == 0xe0434352) && InterlockedCompareExchange(&sawException, 1, 0) == 0) {
        ULONG_PTR low, high;
        GetCurrentThreadStackLimits(&low, &high);
        auto sp = event->ContextRecord->Rsp;
        printf("first-chance code=0x%08lX tid=%lu stack=%p..%p rsp=%p\n",
               code, GetCurrentThreadId(), (void*)low, (void*)high, (void*)sp);
    }
    return EXCEPTION_CONTINUE_SEARCH;
}

static void Fail(const char* operation)
{
    DWORD error = GetLastError();
    printf("%s failed with Windows error %lu\n", operation, error);
    ExitProcess(20);
}

static VOID WINAPI Unused(void*) { ExitProcess(21); }
static VOID WINAPI Game(void* enterFramework)
{
    ULONG_PTR low, high;
    GetCurrentThreadStackLimits(&low, &high);
    printf("game tid=%lu stack=%p..%p\n", GetCurrentThreadId(), (void*)low, (void*)high);
    if (enterFramework) {
        printf("step Calling .NET Framework on game thread %lu to simulate another mod.\n", GetCurrentThreadId());
        auto module = LoadLibraryW(L".\\Entry.dll");
        if (!module) Fail("Loading the .NET Framework helper");
        auto enter = reinterpret_cast<void(*)()>(GetProcAddress(module, "Enter"));
        if (!enter) Fail("Resolving Enter");
        enter();
        if (!GetModuleHandleW(L"clr.dll")) Fail("Checking for clr.dll");
        printf("framework tid=%lu module=clr.dll\n", GetCurrentThreadId());
    }
    printf("step Loading RDR2Coop.asi on game thread %lu (%llu MiB stack).\n",
           GetCurrentThreadId(), (high - low) / (1024 * 1024));
    if (!LoadLibraryW(L".\\RDR2Coop.asi")) Fail("Loading RDR2Coop.asi");
    if (!AddVectoredExceptionHandler(1, Observe)) Fail("Registering the exception observer");
    printf("step Releasing %u MiB so Windows can place Co-op's stack below the game's.\n", reserveMiB);
    DeleteFiber(reservedFiber);
    RunScript();
}

extern "C" __declspec(dllexport) void RunScenario(int warm)
{
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    setvbuf(stdout, nullptr, _IONBF, 0);
    if (!ConvertThreadToFiber(nullptr)) Fail("ConvertThreadToFiber");
    // Release this slot immediately before Co-op creates its own 16 MiB fiber. Windows can
    // then reuse the lower address. Both runs make and free exactly the same reservations.
    reservedFiber = CreateFiberEx(4096, reserveMiB * 1024 * 1024, 0, Unused, nullptr);
    if (!reservedFiber) Fail("Reserving a lower stack");
    auto game = CreateFiberEx(4096, 1024 * 1024, 0, Game, warm ? &warm : nullptr);
    if (!game) Fail("Creating the game fiber");
    SwitchToFiber(game);
    ExitProcess(23);
}
