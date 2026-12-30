# Reproduce RDR2 Co-op issue #142

This runs Co-op's loader without launching the game. Use 64-bit Python 3.11 or newer on Windows, Visual Studio Build Tools with x64 C++ and C++/CLI support, .NET Framework 4.8 or 4.8.1, and the .NET 9 SDK. The runner builds the test DLLs in a temporary directory.

From the repository root, pass the [Co-op 0.9.2 release ZIP](https://github.com/BigCheeseThe3st/rdr2-coop/releases/tag/v0.9.2).

```powershell
python tools/repro-142/repro.py "C:\Downloads\RDR2-Coop-0.9.2.zip"
```

For a local build, pass the directory containing `RDR2Coop.asi` and the `RDR2Coop` folder with Core, API and the bundled runtime.

```powershell
python tools/repro-142/repro.py .\dist
```

The script runs the loader from a temporary directory with a mock ScriptHook and one small C# script. Use a trusted Co-op build. Neither the game folder nor its saves are used.

## Results

- `REPRODUCED` (exit 1) means the control passed and early .NET Framework entry led to `0xC00000FD` in `AssemblyLoadContext.LoadFromStream`.
- `PASS` (exit 0) means both runs completed, with managed startup and reloads on one worker and native calls on the expected game fiber.
- `INCONCLUSIVE` (exit 3) means eight warm launches completed without a crash or a verified dedicated worker. Windows chooses the stack addresses, so the failure can depend on the machine.
- Exit 2 means a build, setup or test failure. The script prints the path to a text report with compiler output, loader hashes, stack information and Co-op's host and core logs.

The console shows the source path, loader hashes, thread IDs, stack ranges, exit code and checks for each run. The report also includes complete compiler output, the child process output and both Co-op logs. In the stock loader, `host/RDR2Coop.cpp` creates the 16 MiB fiber in `OnManagedFiber` and switches the game thread onto it. `api/Core/ScriptDomain.cs` then calls `AssemblyLoadContext.LoadFromStream`. A warm run with `originalThread=1`, `belowOriginal=1`, exit `0xC00000FD` and zero probe constructors shows that the crash happened on that path before the script started.

## What triggers the crash

Both processes reserve a 16 MiB fiber stack, create the 1 MiB game fiber and free the first reservation before Co-op creates its own stack. Windows can then reuse the lower address. The warm run also makes a single .NET Framework call on the game fiber before invoking Co-op's registered callback. This lets the Framework CLR cache the original stack limits.

The official 0.9.2 loader can then crash while loading `Probe.dll`, before the constructor runs. The observer records the Windows stack and stack pointer at the first exception. An exception also occurs during healthy loads. The patch keeps .NET work on a dedicated thread with a stable stack. The test checks script construction, keyboard input, Insert reload, a simulated save reload and native-call dispatch.

This reproduces the suspected mechanism in [issue #142](https://github.com/BigCheeseThe3st/rdr2-coop/issues/142) with a controlled early .NET entry.
