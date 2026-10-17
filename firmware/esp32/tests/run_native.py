"""Compile + execute native C++11 assert tests using an EXISTING host compiler.
No downloads. Usage: python tests/run_native.py [--compiler PATH]
MSVC cl.exe needs its developer environment already initialized.
Exit 2 means no supported native compiler; cross compilers are not native tests.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    # Consoles with a legacy code page cannot print non-ASCII project paths.
    sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler")
    args = parser.parse_args()
    compiler = args.compiler
    if not compiler:
        compiler = next((p for name in ("g++", "clang++", "cl")
                         if (p := shutil.which(name))), None)
    if not compiler:
        print("NOT RUN: no existing g++ / clang++ / cl native compiler found.", file=sys.stderr)
        return 2
    name = Path(compiler).name.lower()
    if any(tag in name for tag in ("xtensa", "avr", "arm-none", "riscv")):
        print("NOT RUN: cross compiler cannot execute native assert tests.", file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parent.parent
    out = root / ".build" / "native"
    out.mkdir(parents=True, exist_ok=True)
    # Paths relative to the firmware root: compilers on Windows may mangle non-ASCII absolute paths.
    executable = Path(".build") / "native" / ("native_tests.exe" if os.name == "nt" else "native_tests")
    include = Path("lib") / "robot_core" / "src"
    sources = [include / f for f in ("protocol.cpp", "safety.cpp", "ultrasonic.cpp", "mecanum.cpp")]
    sources.append(Path("tests") / "native_tests.cpp")
    if name in ("cl", "cl.exe"):
        # MSVC has no /std:c++11 switch; GCC/Clang provide exact C++11 validation.
        command = [compiler, "/nologo", "/EHsc", "/W4", "/WX", "/UNDEBUG",
                   f"/I{include}", *map(str, sources), f"/Fe:{executable}"]
    else:
        command = [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                   "-UNDEBUG", "-I", str(include), *map(str, sources), "-o", str(executable)]
    print("Compiling:", subprocess.list2cmdline(command), flush=True)
    # Inherited stdio avoids named-pipe restrictions; output remains visible.
    subprocess.run(command, cwd=root, check=True)
    subprocess.run([str(root / executable)], cwd=out, check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
