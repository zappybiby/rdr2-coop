# Reproduce RDR2 Co-op [issue #142](https://github.com/BigCheeseThe3st/rdr2-coop/issues/142)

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

## Reading the result

The control starts Co-op directly. The second process runs .NET Framework on the game thread first, then starts the same Co-op build.

- `REPRODUCED` (exit 1) means the control completed and the second scenario exited with `0xC00000FD` before the probe started. The console shows the last Core message and the actual managed stack in call order. Look for `ScriptDomain.LoadScriptsFromAssembly` calling `AssemblyLoadContext.LoadFromStream`.
- `PASS` (exit 0) means each process used one worker thread and stack for startup, Insert reload and a simulated save reload. The runner also checks ticks, F6 presses and releases, and which fiber ran each mock native call.
- `INCONCLUSIVE` (exit 3) means the probe still ran on the game thread and all eight attempts with .NET Framework first completed.
- Exit 2 means setup, the control or another check failed. The console identifies the failed step.

The text report starts with the same summary. It includes the build output, file hashes, every attempt, the original stack trace and Co-op's Host and Core logs.

## Why stack placement matters

In 0.9.2, `OnManagedFiber` in `host/RDR2Coop.cpp` switches the game thread to a 16 MiB stack. If .NET Framework ran earlier, it may still use the original stack limits. Both scenarios free a 16 MiB reservation just before Co-op starts so Windows can place the new stack below the original one. Placement varies between launches.

The observer samples Windows stack bounds and the stack pointer at the first C++ or CLR exception. Healthy runs can raise that exception too. Use the process exit code to identify the crash. The sample shows where Windows placed the stack. Any limits cached inside the CLR are inferred.
