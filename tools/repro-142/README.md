# Reproduce RDR2 Co-op issue #142

## How it reproduces the crash

Lenny's Mod Loader (LML) can run .NET Framework code on the game thread before Co-op starts. Co-op 0.9.2 switches that same thread to a 16 MiB fiber and uses .NET 9 to load scripts. If .NET Framework's exception handler uses the original stack bounds, `clr.dll` can report a stack overflow on a fiber with room left. [Crash report](https://github.com/BigCheeseThe3st/rdr2-coop/issues/142) · [LML startup observation](https://github.com/BigCheeseThe3st/rdr2-coop/issues/142#issuecomment-8227591870)

The test runs Co-op's real loader and Core outside the game with a mock ScriptHook and a small C# script. The first launch starts Co-op directly. The second runs .NET Framework on the game thread first to simulate LML. Co-op 0.9.2 makes the same fiber switch and `AssemblyLoadContext.LoadFromStream` call it makes in the game.

Just before Co-op's startup callback, the test frees a 16 MiB reservation so Windows can place the fiber below the original stack. Stack placement varies between launches.

## Run it

Use Windows with 64-bit Python 3.11 or newer, Visual Studio Build Tools with x64 C++ and C++/CLI support, .NET Framework 4.8 or 4.8.1, and the .NET 9 SDK. The test builds and runs in a temporary directory.

From the repository root, run the script against the original release ZIP. [Download Co-op 0.9.2](https://github.com/BigCheeseThe3st/rdr2-coop/releases/tag/v0.9.2)

```powershell
python tools/repro-142/repro.py "C:\Downloads\RDR2-Coop-0.9.2.zip"
```

To check the fix, build `fix/142-managed-thread` and pass its `dist` folder. It must contain `RDR2Coop.asi` and the `RDR2Coop` folder with Core, API and the bundled runtime. [PR branch](https://github.com/zappybiby/rdr2-coop/tree/fix/142-managed-thread)

```powershell
python tools/repro-142/repro.py "C:\path\to\rdr2-coop-pr\dist"
```

## Reading the result

- `REPRODUCED` (exit 1). Co-op alone worked. With .NET Framework first, the process exited with `0xC00000FD` during `LoadFromStream`, before the first script started. That matches the exit code and startup phase in issue #142.
- `PASS` (exit 0). Each launch kept script startup and reloads on one worker thread. Native calls stayed on the game fiber.
- `INCONCLUSIVE` (exit 3). All eight attempts with .NET Framework first completed and scripts still ran on the game thread.
- Exit 2 means setup or a test check failed.

The report includes Co-op's logs and the managed stack trace on a crash. It also shows the stack pointer and bounds at the first C++ or CLR exception. The process exit code identifies the crash.
