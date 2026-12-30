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
    for file in LOADER_FILES[:2]:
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
    log(compiler.stdout.replace(str(target), "[test]"), console=False)
    if compiler.returncode != 0:
        raise RuntimeError("Build failed. See the report for compiler output and check the prerequisites.")


def launch(target, mode, log):
    core = target / "scripts" / "RDR2Coop.Core.log"
    core.unlink(missing_ok=True)
    run = subprocess.run(
        [sys.executable, "-I", str(__file__), "--child", mode],
        cwd=target,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=45,
    )
    code = run.returncode & 0xFFFFFFFF
    log(f"{mode} exit 0x{code:08X}")
    for line in run.stdout.splitlines():
        if line != "tick":
            log(
                line,
                console=line.startswith(("game ", "exception ", "Probe ", "finished "))
                or "LoadFromStream(" in line
                or "Entered .NET Framework" in line
                or line.startswith(("The loader went idle.", "ScriptHook registration failed.")),
            )
    core_text = ""
    for name in ("Host", "Core"):
        path = target / "scripts" / f"RDR2Coop.{name}.log"
        if path.exists():
            contents = path.read_text(encoding="utf-8", errors="replace")
            log(f"{name} log\n{contents.replace(str(target), '[test]')}", console=False)
            for line in contents.splitlines():
                if "[ERROR]" in line or "entry point" in line or "loader idle" in line:
                    log(f"{name}: {line}")
            if name == "Core":
                core_text = contents
    return code, run.stdout, core_text


def check_result(result):
    code, output, core = result
    lines = output.splitlines()
    starts = re.findall(r"(?m)^Probe tid=(\d+) fiber=(True|False)$", output)
    completed = (
        code == 0
        and len(starts) == 3
        and lines.count("tick") == 16
        and lines.count("down 117") == lines.count("up 117") == 3
        and "Reloading scripts (Insert)" in core
        and "[ERROR]" not in core
    )
    game_thread = re.search(r"(?m)^game tid=(\d+)", output)
    on_worker = (
        completed
        and len(set(starts)) == 1
        and starts[0][1] == "False"
        and game_thread
        and starts[0][0] != game_thread[1]
        and "otherThread=0 otherFiber=0" in output
    )
    return completed, on_worker


def report_checks(result, log):
    code, output, _ = result
    starts = re.findall(r"(?m)^Probe tid=(\d+) fiber=(True|False)$", output)
    completed, on_worker = check_result(result)
    log(
        f"Checks: constructors={len(starts)}/3, ticks={output.splitlines().count('tick')}/16, "
        f"key-down={output.splitlines().count('down 117')}/3, "
        f"key-up={output.splitlines().count('up 117')}/3, "
        f"completed={completed}, dedicated-worker={on_worker}, exit=0x{code:08X}"
    )
    return completed, on_worker


def compare(target, log):
    log("Stock loader path: host/RDR2Coop.cpp OnManagedFiber creates a 16 MiB fiber and switches to it.")
    log("Managed load: api/Core/ScriptDomain.cs LoadScript calls AssemblyLoadContext.LoadFromStream.")
    log("The exception line records the first managed exception. It can also appear in a passing run.")
    log("Control runs Co-op directly.")
    completed, cold_worker = report_checks(launch(target, "cold", log), log)
    if not completed:
        log("CONTROL FAILED. See the report for the loader output.")
        return 2
    log("Repro enters .NET Framework on the game thread before Co-op starts.")
    for attempt in range(1, WARM_ATTEMPTS + 1):
        log(f"Warm run {attempt}/{WARM_ATTEMPTS}")
        result = launch(target, "warm", log)
        code, output, _ = result
        completed, warm_worker = report_checks(result, log)
        if code == OVERFLOW and "LoadFromStream(" in output:
            log("REPRODUCED 0xC00000FD in LoadFromStream.")
            log("The early Framework call and Co-op's managed fiber used the game thread; the exception observer")
            log("recorded its stack pointer below that thread's original stack before the probe constructor ran.")
            return 1
        if not completed:
            log("TEST FAILED. See the report for the loader output.")
            return 2
        if cold_worker and warm_worker:
            log("PASS. Stable worker, native calls on the game fiber, input and both reloads.")
            return 0
    log(f"INCONCLUSIVE. {WARM_ATTEMPTS} warm launches finished without confirming the fix.")
    return 3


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
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", prefix="RDR2-Coop-142-", suffix=".txt", delete=False
    ) as report:
        def log(line, *, console=True):
            report.write(line + "\n")
            report.flush()
            if console:
                print(line, flush=True)

        try:
            log(f"Source: {args.source.resolve()}")
            log(f"Environment: {platform.platform()}, Python {platform.python_version()}, x64")
            with tempfile.TemporaryDirectory(prefix="rdr2-coop-142-") as folder:
                target = Path(folder)
                stage(args.source.resolve(), target, log)
                build(target, log)
                return compare(target, log)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, subprocess.TimeoutExpired) as error:
            log(f"ERROR {error}")
            return 2
        finally:
            print(f"Report saved to {report.name}")


if __name__ == "__main__":
    raise SystemExit(main())
