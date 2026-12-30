// One managed call puts .NET Framework on the original stack before Co-op starts.
static void EnterFramework()
{
    System::GC::KeepAlive(System::Threading::Thread::CurrentThread);
}

#pragma unmanaged
extern "C" __declspec(dllexport) void Enter()
{
    EnterFramework();
}
