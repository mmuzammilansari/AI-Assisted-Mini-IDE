"""Runs NASM with fixed arguments to turn assembly into a .COM binary."""

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.compiler.codegen import GeneratedCode, Location
from app.schemas import Diagnostic

NASM_TIMEOUT_SECONDS = 10
# Generated code starts with 'cpu 8086' itself; hand-written code gets it without shifting its lines.
HAND_WRITTEN_OPTIONS = ["--before", "cpu 8086"]
MAX_COM_SIZE = 0xF000  # leaves about 4 KB of the 64 KB segment for the stack

ERROR_LINE = re.compile(r"^.*?input\.asm:(\d+): (?:fatal|panic|error): (.*)$", re.MULTILINE)
LISTING_LINE = re.compile(r"^\s*(\d+) ([0-9A-Fa-f]{8}) ", re.MULTILINE)


@dataclass
class AssemblyResult:
    binary: bytes = b""
    diagnostics: list[Diagnostic] = field(default_factory=list)
    # Memory address of an instruction -> source line and column.
    address_map: dict[int, Location] = field(default_factory=dict)
    # Memory address of an instruction -> assembly line number.
    line_map: dict[int, int] = field(default_factory=dict)


def find_nasm() -> str | None:
    """NASM_PATH, then PATH, then the folders the Windows installer uses."""
    configured = os.environ.get("NASM_PATH")
    if configured:
        return configured if Path(configured).is_file() else None
    found = shutil.which("nasm")
    if found:
        return found
    for variable, folder in (("LOCALAPPDATA", "bin/NASM"), ("ProgramFiles", "NASM")):
        base = os.environ.get(variable)
        candidate = Path(base, folder, "nasm.exe") if base else None
        if candidate and candidate.is_file():
            return str(candidate)
    return None


def _error(code: str, message: str, location: Location = (1, 1)) -> Diagnostic:
    return Diagnostic(
        severity="error", message=message, line=location[0], column=location[1], code=code, source="assembler"
    )


def assemble(generated: GeneratedCode) -> AssemblyResult:
    nasm = find_nasm()
    if nasm is None:
        return AssemblyResult(diagnostics=[_error(
            "ASM001", "NASM was not found. Install it from https://www.nasm.us, then add it to PATH or set NASM_PATH.",
        )])

    # The directory and everything in it is deleted when the block ends.
    with tempfile.TemporaryDirectory(prefix="pegasus-") as folder:
        workdir = Path(folder)
        (workdir / "input.asm").write_text(
            generated.assembly, encoding="cp437", errors="replace", newline="\n")
        try:
            process = subprocess.run(
                [nasm, *(HAND_WRITTEN_OPTIONS if generated.hand_written else []),
                 "-f", "bin", "input.asm", "-o", "output.com", "-l", "output.lst"],
                cwd=workdir, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                timeout=NASM_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            return AssemblyResult(diagnostics=[_error("ASM003", "NASM took too long and was stopped")])
        except OSError:
            return AssemblyResult(diagnostics=[_error("ASM001", "NASM could not be started. Check NASM_PATH.")])

        if process.returncode != 0:
            return AssemblyResult(diagnostics=_nasm_errors(process.stderr + process.stdout, generated))
        binary = (workdir / "output.com").read_bytes()
        listing = (workdir / "output.lst").read_text(encoding="cp437")

    if len(binary) > MAX_COM_SIZE:
        return AssemblyResult(diagnostics=[_error("ASM004", "The program is too large for a .COM file")])
    line_map = _line_map(listing, generated)
    address_map = {address: generated.source_map[line] for address, line in line_map.items() if line in generated.source_map}
    return AssemblyResult(binary, [], address_map, line_map)


def _nasm_errors(output: str, generated: GeneratedCode) -> list[Diagnostic]:
    diagnostics = []
    for number, message in ERROR_LINE.findall(output):
        line, message = int(number), message.strip()
        if "cpu level" in message:
            message += ". It needs a newer CPU than the 8086 (for example, 'shl ax, 4' must be 'mov cl, 4' then 'shl ax, cl')"
        if generated.hand_written:
            diagnostics.append(_error("ASM002", f"NASM: {message}", generated.source_map.get(line, (line, 1))))
        else:
            diagnostics.append(_error(
                "ASM002", f"NASM: {message} (assembly line {line})", generated.source_map.get(line, (1, 1))))
    return diagnostics or [_error("ASM002", "NASM could not assemble the program")]


def _line_map(listing: str, generated: GeneratedCode) -> dict[int, int]:
    lines: dict[int, int] = {}
    for number, offset in LISTING_LINE.findall(listing):
        # Hand-written data sections restart at offset 0, so only the mapped code lines count.
        if not generated.hand_written or int(number) in generated.source_map:
            lines.setdefault(0x100 + int(offset, 16), int(number))
    return lines
