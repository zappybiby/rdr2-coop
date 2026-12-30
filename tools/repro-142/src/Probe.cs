using System;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using RDR2DN;
using Memory = RDR2DN.NativeMemory;

// The stock failure occurs during LoadFromStream, before this constructor runs.
public unsafe class Probe : RDR2.Script
{
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("kernel32.dll")] static extern bool IsThreadAFiber();
    [DllImport("kernel32.dll")] static extern void GetCurrentThreadStackLimits(out nuint low, out nuint high);

    static void Check(bool passed, [CallerArgumentExpression("passed")] string check = "")
    {
        if (passed) return;
        WriteLine($"Probe check failed: {check}");
        Environment.Exit(31);
    }

    public Probe()
    {
        GetCurrentThreadStackLimits(out var low, out var high);
        WriteLine($"Probe tid={GetCurrentThreadId()} fiber={IsThreadAFiber()} stack={low:X16}..{high:X16}");
        Check(Memory.GetGameVersion() == 16);
        Check(*NativeFunc.InvokeInternal(0xAC02, new ulong[] { 9, 12 }) == 21);
        Check(NativeFunc.InvokeInternal(0xAC04, Array.Empty<ulong>()) == null);
        KeyDown += (sender, e) => WriteLine("down " + (int)e.KeyCode);
        KeyUp += (sender, e) => WriteLine("up " + (int)e.KeyCode);
        Tick += (sender, e) => {
            int[] peds = new int[2];
            Check(Memory.worldGetAllPeds(peds, 2) == 1 && peds[0] == 7);
            Check(*(ulong*)Memory.GetGlobalPtr(45) == 998);
            int value = 0;
            ulong* args = stackalloc ulong[1] { (ulong)&value };
            NativeFunc.Invoke(0xAC05, args, 1);
            Check(value == 902);
            Check(*NativeFunc.Invoke(0xAC02, new ulong[] { 17, 23 }) == 40);
            WriteLine("tick");
        };
    }

    static void WriteLine(string line)
    {
        Console.WriteLine(line);
        Console.Out.Flush();
    }
}
