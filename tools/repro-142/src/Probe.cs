using System;
using System.Runtime.InteropServices;
using RDR2DN;
using Memory = RDR2DN.NativeMemory;

// The stock failure occurs during LoadFromStream, before this constructor runs.
public unsafe class Probe : RDR2.Script
{
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("kernel32.dll")] static extern bool IsThreadAFiber();

    static void Check(bool passed)
    {
        if (!passed) Environment.Exit(31);
    }

    public Probe()
    {
        Console.WriteLine($"Probe tid={GetCurrentThreadId()} fiber={IsThreadAFiber()}");
        Console.Out.Flush();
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
