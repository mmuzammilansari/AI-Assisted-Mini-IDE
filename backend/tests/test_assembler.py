import subprocess
from pathlib import Path

import pytest

from app.compiler import assembler
from app.compiler.codegen import GeneratedCode
from app.compiler.service import compile_source, run_source
from tests.conftest import needs_nasm, only_error


def hide_nasm(monkeypatch):
    monkeypatch.setattr(assembler.shutil, "which", lambda _: None)
    for name in ("NASM_PATH", "LOCALAPPDATA", "ProgramFiles"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("action", [compile_source, run_source])
def test_nasm_unavailable(monkeypatch, action):
    hide_nasm(monkeypatch)
    result = action("int a = 1;")
    error = only_error(result)
    assert (error.code, error.source, result.stage) == ("ASM001", "assembler", "assembler")
    assert "NASM" in error.message
    assert "org 100h" in result.assembly  # still useful to look at


def test_nasm_path_that_does_not_exist(monkeypatch):
    monkeypatch.setenv("NASM_PATH", "/no/such/nasm")
    assert assembler.find_nasm() is None


def test_nasm_path_wins(monkeypatch, tmp_path):
    fake = tmp_path / "nasm"
    fake.write_text("")
    monkeypatch.setenv("NASM_PATH", str(fake))
    assert assembler.find_nasm() == str(fake)


def test_timeout_and_safe_invocation(monkeypatch, tmp_path):
    calls = []

    def fake_run(command, **options):
        calls.append((command, options))
        raise subprocess.TimeoutExpired(command, 1)

    monkeypatch.setattr(assembler, "find_nasm", lambda: "nasm")
    monkeypatch.setattr(assembler.subprocess, "run", fake_run)
    result = assembler.assemble(GeneratedCode("org 100h\n"))
    assert result.diagnostics[0].code == "ASM003"
    command, options = calls[0]
    assert command == ["nasm", "-f", "bin", "input.asm", "-o", "output.com", "-l", "output.lst"]
    assert options["timeout"] and not options.get("shell")
    assert not Path(options["cwd"]).exists()


@needs_nasm
def test_nasm_errors_map_to_source_lines():
    result = assembler.assemble(GeneratedCode("org 100h\nmov ax, nowhere\n", {2: (7, 3)}))
    error = result.diagnostics[0]
    assert (error.code, error.line, error.column) == ("ASM002", 7, 3)
    assert "nowhere" in error.message and "assembly line 2" in error.message
