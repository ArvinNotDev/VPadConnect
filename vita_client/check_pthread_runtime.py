#!/usr/bin/env python3
"""Check Vita pthread startup order and the app's first-thread smoke test."""

from __future__ import annotations

import argparse
import re
import subprocess
import tempfile
from pathlib import Path


def run(command: list[str]) -> str:
    return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT)


def check(elf: Path, nm: str, objcopy: str, objdump: str) -> None:
    symbol_output = run([nm, "-a", "-C", "-n", str(elf)])
    symbols: dict[str, int] = {}
    for line in symbol_output.splitlines():
        match = re.match(r"^([0-9a-fA-F]+)\s+\w\s+(.+)$", line)
        if match:
            symbols[match.group(2)] = int(match.group(1), 16)

    required = (
        "pthread_setup",
        "pthread_init",
        "__sinit",
        "_GLOBAL__sub_I_main",
        "vpad::pthread_startup_self_test()",
    )
    missing = [name for name in required if name not in symbols]
    if missing:
        raise RuntimeError("linked Vita pthread startup symbols missing: " + ", ".join(missing))

    with tempfile.TemporaryDirectory(prefix="vpad-pthread-check-") as directory:
        init_array_path = Path(directory) / "init_array.bin"
        run(
            [
                objcopy,
                "--dump-section",
                f".init_array={init_array_path}",
                str(elf),
            ]
        )
        section = init_array_path.read_bytes()

    if len(section) % 4:
        raise RuntimeError(".init_array section has an invalid size")
    entries = [
        int.from_bytes(section[offset : offset + 4], "little") & ~1
        for offset in range(0, len(section), 4)
    ]
    setup_index = next(
        (i for i, address in enumerate(entries) if address == (symbols["pthread_setup"] & ~1)),
        None,
    )
    app_globals_index = next(
        (
            i
            for i, address in enumerate(entries)
            if address == (symbols["_GLOBAL__sub_I_main"] & ~1)
        ),
        None,
    )
    if setup_index is None or app_globals_index is None:
        raise RuntimeError("pthread_setup or app global constructor is absent from .init_array")
    if setup_index >= app_globals_index:
        raise RuntimeError("Vita pthread setup does not precede the app's C++ global constructors")

    setup_disassembly = run(
        [objdump, "-d", "-C", "--disassemble=pthread_setup", str(elf)]
    )
    init_call = setup_disassembly.find("<pthread_init>")
    reent_call = setup_disassembly.find("<__sinit>")
    if init_call < 0 or reent_call < 0 or init_call >= reent_call:
        raise RuntimeError("Vita pthread_setup does not call pthread_init before __sinit")

    disassembly = run([objdump, "-d", "-C", "--disassemble=main", str(elf)])
    probe = re.search(
        r"^\s*([0-9a-fA-F]+):.*<vpad::pthread_startup_self_test\(\)>",
        disassembly,
        re.MULTILINE,
    )
    first_vita_api = re.search(
        r"^\s*([0-9a-fA-F]+):.*<sceCtrlSetSamplingMode>",
        disassembly,
        re.MULTILINE,
    )
    if not probe or not first_vita_api:
        raise RuntimeError("main lacks the pthread startup probe or controller initialization")
    if int(probe.group(1), 16) >= int(first_vita_api.group(1), 16):
        raise RuntimeError("pthread create/join smoke test is not first in main")

    probe_disassembly = run(
        [
            objdump,
            "-d",
            "-C",
            "--disassemble=vpad::pthread_startup_self_test()",
            str(elf),
        ]
    )
    if "std::thread::_M_start_thread" not in probe_disassembly:
        raise RuntimeError("startup self-test does not create a std::thread")
    if "std::thread::join()" not in probe_disassembly:
        raise RuntimeError("startup self-test does not join its std::thread")

    print("[pthread-startup-check] OK pthread_setup, pthread_init, and __sinit linked")
    print("[pthread-startup-check] OK pthread_init precedes __sinit")
    print("[pthread-startup-check] OK Vita pthread setup precedes app C++ globals")
    print("[pthread-startup-check] OK std::thread create/join probe precedes Vita app startup")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--nm", required=True)
    parser.add_argument("--objcopy", required=True)
    parser.add_argument("--objdump", required=True)
    args = parser.parse_args()
    try:
        check(args.elf, args.nm, args.objcopy, args.objdump)
    except (OSError, subprocess.CalledProcessError, RuntimeError) as error:
        parser.exit(1, f"pthread startup validation failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
