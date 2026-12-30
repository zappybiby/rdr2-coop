"""Compare Co-op startup with and without early .NET Framework entry."""

import argparse
import ctypes
import hashlib
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import zipfile


HERE = Path(__file__).resolve().parent
OVERFLOW = 0xC00000FD
WARM_ATTEMPTS = 8
STOCK_SHA256 = "4ac21752dcc75e98ef64d556ab739b15098a7349034451e36cce32f7b34300a1"
LOADER_FILES = (
    "RDR2Coop.asi",
    "RDR2Coop/RDR2Coop.Core.dll",
    "RDR2Coop/RDR2Coop.Api.dll",
    "RDR2Coop/RDR2Coop.Core.runtimeconfig.json",
    "RDR2Coop/RDR2Coop.Core.deps.json",
)
RUNTIME_DIRS = (
    "RDR2Coop/runtime/host/fxr",
    "RDR2Coop/runtime/shared/Microsoft.NETCore.App",
)
RUNTIME_FILE = re.compile(
    rf"({'|'.join(re.escape(p) for p in RUNTIME_DIRS)})/[0-9]+\.[0-9]+\.[0-9]+/[\w.-]+\.(dll|json)\Z"
)


def stage(source, target, log):
    """Extract the loader and runtime without copying any gameplay DLLs."""
    (target / "RDR2Coop").mkdir()
    if source.is_dir():
        if not (source / LOADER_FILES[0]).is_file():
            source = source / "RDR2-Coop"
        for file in LOADER_FILES:
            path = source / file
            if path.is_file():
                shutil.copyfile(path, target / file)
        for folder in RUNTIME_DIRS:
            for path in (source / folder).glob("*/*"):
                relative = path.relative_to(source).as_posix()
                if RUNTIME_FILE.fullmatch(relative) and path.is_file():
                    dest = target / relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, dest)
    else:
        with source.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        log(f"ZIP SHA-256 {sha}")
        if sha == STOCK_SHA256:
            log("Official Co-op 0.9.2 archive verified.")
        with zipfile.ZipFile(source) as archive:
            prefix = "RDR2-Coop/" if f"RDR2-Coop/{LOADER_FILES[0]}" in archive.namelist() else ""
            for entry in archive.infolist():
                if not entry.filename.startswith(prefix):
                    continue
                relative = PurePosixPath(entry.filename.removeprefix(prefix)).as_posix()
                if relative in LOADER_FILES or RUNTIME_FILE.fullmatch(relative):
                    dest = target / relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as contents, dest.open("xb") as output:
                        shutil.copyfileobj(contents, output)
    for file in LOADER_FILES[:-1]:
        if not (target / file).is_file():
            raise ValueError(f"Missing {file}. Use a Co-op release ZIP or built dist folder.")
    for folder, dll in zip(RUNTIME_DIRS, ("hostfxr.dll", "coreclr.dll")):
        if not any((target / folder).glob(f"*/{dll}")):
            raise ValueError(f"Missing the bundled {dll} under {folder}.")
    for file in LOADER_FILES[:3]:
        with (target / file).open("rb") as stream:
            log(f"{file} SHA-256 {hashlib.file_digest(stream, 'sha256').hexdigest()}")


def build(target, log):
    shutil.copytree(HERE / "src", target / "src")
    env = os.environ.copy()
    env["REPRO_BUILD_DIR"] = str(target)
    compiler = subprocess.run(
        ["cmd.exe", "/d", "/c", "build.cmd"],
        cwd=HERE,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=180,
    )
    log(compiler.stdout.replace(str(target), "[test]"))
    if compiler.returncode != 0:
        raise RuntimeError("Build failed. See the report for compiler output and check the prerequisites.")


def stack_size(low, high):
    return f"{(int(high, 16) - int(low, 16)) / (1024 * 1024):g} MiB"


class Run:
    """Measurements from one loader process."""

    def __init__(self, code, output, host, core):
        self.code = code
        self.output = output
        self.host = host
        self.core = core
        self.frames = re.findall(r"(?m)^\s*at ([^( \n]+)\(", output)
        self.game = re.search(r"(?m)^game tid=(\d+) stack=([0-9A-F]+)\.\.([0-9A-F]+)$", output)
        self.starts = re.findall(r"(?m)^Probe tid=(\d+) fiber=(True|False) stack=([0-9A-F]+)\.\.([0-9A-F]+)$", output)
        self.framework = re.search(r"(?m)^framework tid=(\d+) module=clr\.dll$", output)
        lines = output.splitlines()
        self.ticks = lines.count("tick")
        self.down = lines.count("down 117")
        self.up = lines.count("up 117")
        end = re.search(r"(?m)^finished frames=(\d+) natives=(\d+) otherThread=(\d+) otherFiber=(\d+)$", output)
        self.frames_run, self.calls, self.other_thread, self.other_fiber = (
            map(int, end.groups()) if end else (0, 0, 0, 0)
        )

    def startup_overflow(self):
        return (
            self.game is not None and self.framework is not None and self.game[1] == self.framework[1]
            and self.code == OVERFLOW and not self.starts
            and "System.Runtime.Loader.AssemblyLoadContext.LoadFromStream" in self.frames
            and "RDR2DN.ScriptDomain.LoadScriptsFromAssembly" in self.frames
        )

    def worker(self):
        return (
            self.game is not None and len(self.starts) == 3 and len(set(self.starts)) == 1
            and self.starts[0][1] == "False" and self.starts[0][0] != self.game[1]
        )

    def problem(self, early_framework):
        if "[ERROR]" in self.core:
            return next(line for line in self.core.splitlines() if "[ERROR]" in line)
        if self.code:
            if missing := re.search(r"entry point (.+)", self.host):
                return missing[1]
            if error := re.search(r"(?m)^.*(?:failed|went idle).*$", self.output):
                return error[0]
            return f"Process exited with 0x{self.code:08X}."
        if not self.game or bool(self.framework) != early_framework:
            return "Missing or unexpected startup measurements."
        if self.framework and self.framework[1] != self.game[1]:
            return ".NET Framework ran on a different thread from the game callback."
        if "Reloading scripts (Insert)" not in self.core:
            return "Co-op did not log an Insert reload."
        # Count starts in the actual intervals between the mock's two reload requests.
        phases = re.split(r"(?m)^(?:Insert pressed|callback frame=8 .*)$", self.output)
        if len(phases) != 3:
            return "Missing or repeated reload markers in the ScriptHook trace."
        for label, phase in zip(("Startup", "Insert reload", "Simulated save reload"), phases):
            count = phase.count("Probe tid=")
            if count != 1:
                return f"{label} recorded {count} probe starts, expected one."
        if len(self.starts) != 3:
            return "Missing stack measurements for one or more probe starts."
        if self.frames_run != 16 or self.ticks != 16:
            return f"Recorded {self.ticks}/16 script ticks and {self.frames_run}/16 game frames."
        if self.down != 3 or self.up != 3:
            return f"Recorded {self.down}/3 F6 presses and {self.up}/3 releases."
        if not self.calls:
            return "ScriptHook recorded zero native calls."
        if self.other_thread:
            return f"{self.other_thread:,} of {self.calls:,} native calls ran on another thread."
        if not self.worker() and any(start[0] != self.game[1] for start in self.starts):
            return "The three script starts did not share a single worker thread and stack."
        if self.worker() and self.other_fiber:
            return f"{self.other_fiber:,} of {self.calls:,} native calls ran on another fiber."
        return None

    def thread_summary(self):
        game = self.game[1]
        if self.worker():
            thread, _, low, high = self.starts[0]
            return f"game thread {game}, worker {thread} ({stack_size(low, high)} stack)"
        return f"game thread {game} also ran the probe"

    def crash_details(self):
        lines = []
        if not self.code:
            return []
        if self.core.strip():
            message = re.sub(r"^(?:\[[^\]]+\] )+", "", self.core.strip().splitlines()[-1])
            lines.append(f"  Last Core log           {message}")
        if self.frames:
            lines.append("\n  Managed stack (caller first)")
            lines.extend(f"    {frame}" for frame in reversed(self.frames[:10]))

        # This sample precedes termination. The first C++ or CLR exception can also occur on success.
        sample = re.search(
            r"(?m)^first-chance code=\w+ tid=(\d+) stack=([0-9A-F]+)\.\.([0-9A-F]+) rsp=([0-9A-F]+)$",
            self.output,
        )
        if self.code == OVERFLOW and self.game and sample and sample[1] == self.game[1]:
            original = stack_size(self.game[2], self.game[3])
            active = stack_size(sample[2], sample[3])
            lines.append(f"\n  Game thread {sample[1]} at the first observed exception")
            lines.append(f"    Original stack {original}, active stack {active}.")
            low, high, sp = (int(value, 16) for value in sample.groups()[1:])
            distance = int(self.game[2], 16) - sp
            if low <= sp < high and distance > 0:
                lines.append(f"    Stack pointer {distance:,} bytes below the original lower limit,")
                lines.append(f"    {(sp - low) / (1024 * 1024):.2f} MiB above the active lower limit.")
        return lines


def capture_output(stream, lines, show_steps):
    for line in stream:
        lines.append(line)
        if show_steps and line.startswith("step "):
            print("  " + line.removeprefix("step "), end="", flush=True)


def launch(target, mode, details, *, show_steps=True):
    paths = [target / "scripts" / f"RDR2Coop.{name}.log" for name in ("Host", "Core")]
    for path in paths:
        path.unlink(missing_ok=True)
    lines = []
    try:
        with subprocess.Popen(
            [sys.executable, "-I", str(__file__), "--child", mode],
            cwd=target,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        ) as process:
            # Drain the pipe while the main thread enforces the timeout, even if the loader hangs.
            reader = Thread(target=capture_output, args=(process.stdout, lines, show_steps))
            reader.start()
            try:
                code = process.wait(timeout=45) & 0xFFFFFFFF
            finally:
                if process.poll() is None:
                    process.kill()
                reader.join()
        output = "".join(lines)
        details.append(f"Process exit 0x{code:08X}\n{output}")
    except subprocess.TimeoutExpired as error:
        details.append("".join(lines))
        scenario = "Co-op alone" if mode == "cold" else ".NET Framework first"
        raise RuntimeError(f"{scenario} timed out after 45 seconds.") from error
    finally:
        logs = []
        for path in paths:
            contents = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
            contents = contents.replace(str(target), "[test]")
            details.append(f"{path.name}\n{contents}")
            logs.append(contents)
    return Run(code, output, *logs)


def compare(target, control, details):
    if problem := control.problem(False):
        return 2, ["CONTROL FAILED", f"  {problem}", *control.crash_details()]

    print("\n[2/2] Repeat in a fresh process with .NET Framework first", flush=True)
    for attempt in range(1, WARM_ATTEMPTS + 1):
        if attempt > 1:
            print(f"  Probe.dll loaded. Retrying to vary stack placement ({attempt}/{WARM_ATTEMPTS}).", flush=True)
        details.append(f"=== .NET Framework first, attempt {attempt} ===")
        test = launch(target, "warm", details, show_steps=attempt == 1)
        if test.startup_overflow():
            return 1, [
                f"REPRODUCED   Stack overflow (0x{test.code:08X})",
                "",
                f"  Co-op alone             {control.ticks} ticks, {len(control.starts)} script starts",
                f"  .NET Framework first    Crash before the probe started (attempt {attempt})",
                *test.crash_details(),
            ]
        if problem := test.problem(True):
            return 2, [f"FAILED   .NET Framework first, attempt {attempt}", f"  {problem}", *test.crash_details()]
        if control.worker() != test.worker():
            return 2, ["FAILED   The two launches used different threading models.",
                       f"  Co-op alone             {control.thread_summary()}",
                       f"  .NET Framework first    {test.thread_summary()}"]
        if test.worker():
            return 0, [
                "PASS   Both launches completed",
                "",
                f"  Co-op alone             {control.thread_summary()}",
                f"  .NET Framework first    {test.thread_summary()}",
                "",
                "  The worker stack stayed the same through Insert and simulated save reloads.",
                f"  Each run delivered {test.ticks} ticks, {test.down} F6 presses and {test.up} releases.",
                f"  All {control.calls + test.calls:,} mock native calls ran on the game fiber.",
            ]
    return 3, [
        f"INCONCLUSIVE   All {WARM_ATTEMPTS} launches with .NET Framework first completed.",
        "  The runs did not confirm a dedicated worker. Thread and stack samples are in the report.",
        f"  Co-op alone             {control.thread_summary()}",
        f"  Last attempt            {test.thread_summary()}",
    ]


def child(mode):
    # Each process owns its CLR instances. ProbeHost.dll supplies the game fiber and calls
    # the same registered callback that ScriptHook normally runs.
    root = Path.cwd()
    with os.add_dll_directory(root):
        host = ctypes.WinDLL(str(root / "ProbeHost.dll"))
        host.RunScenario.argtypes = (ctypes.c_int,)
        host.RunScenario.restype = None
        host.RunScenario(mode == "warm")
    return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Co-op release ZIP or built dist directory")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if os.name != "nt" or ctypes.sizeof(ctypes.c_void_p) != 8:
        parser.error("Run on Windows with x64 Python.")
    if args.child:
        return child(str(args.source))
    source = args.source.resolve()
    title = f"RDR2 Co-op #142  |  {source.name}"
    details = [f"Source: {source.name}", f"Environment: {platform.platform()}, Python {platform.python_version()}, x64"]
    try:
        with tempfile.TemporaryDirectory(prefix="rdr2-coop-142-") as folder:
            target = Path(folder)
            stage(source, target, details.append)
            print("Building a mock ScriptHook and a test script (Probe.dll) to run Co-op outside RDR2.", flush=True)
            build(target, details.append)
            print("\n[1/2] Start Co-op alone", flush=True)
            details.append("=== Co-op alone ===")
            control = launch(target, "cold", details)
            if loader := re.search(r"RDR2Coop\.asi (\S+) loaded from", control.host):
                title = f"RDR2 Co-op #142  |  Loader {loader[1]}"
            if api := re.search(r"resolved to API (\d+(?:\.\d+)+)", control.core):
                title += f"  |  API {api[1]}"
            status, summary = compare(target, control, details)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, subprocess.TimeoutExpired) as error:
        status, summary = 2, [f"ERROR   {error}"]

    result = "\n".join(summary)
    print(f"\n{title}\n\n{result}\n")
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", prefix="RDR2-Coop-142-", suffix=".txt", delete=False
    ) as report:
        report.write(f"{title}\n\n{result}\n\n" + "\n".join(details) + "\n")
    print(f"Full report  {report.name}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
