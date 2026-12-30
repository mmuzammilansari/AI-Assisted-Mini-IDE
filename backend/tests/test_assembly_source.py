"""Programs written directly in assembly, and the register trace."""

import pytest
from fastapi.testclient import TestClient

from app import main
from app.compiler import emulator
from app.compiler.service import run_source
from tests.conftest import needs_nasm

client = TestClient(main.app)
EXIT = "\nmov ax, 4C00h\nint 21h\n"


def run(source, stdin="", trace=True):
    return run_source(source, stdin, "asm", trace)


def registers_after(code):
    """Named register values when the given instructions have run."""
    result = run(f"org 100h\n{code}\nlast: nop{EXIT}")
    assert result.success, result.diagnostics
    last = len(result.trace.steps) - 4  # before nop, mov, int
    return dict(zip(result.trace.names, result.trace.steps[last].registers))


@needs_nasm
def test_hello_world_with_data_section():
    source = "section .data\nmsg db 'Hello; 100%', 13, 10, '$'\nsection .text\norg 100h\nmov ax, cs\nmov ds, ax\nmov dx, msg\nmov ah, 9\nint 21h" + EXIT
    result = run(source)
    assert (result.output, result.exit_code, result.diagnostics) == ("Hello; 100%\n", 0, [])
    assert result.assembly == source
    assert result.trace.steps[1].line == 5  # not the .data line that NASM also lists at offset 0


@needs_nasm
def test_trace_follows_every_instruction():
    trace = run("org 100h\nmov ax, 5\nmov bx, 7\nadd ax, bx" + EXIT).trace
    ax, bx, ip = (trace.names.index(name) for name in ("AX", "BX", "IP"))
    assert [step.registers[ax] for step in trace.steps] == [0, 5, 5, 12, 0x4C00, 0x4C00]
    assert [step.registers[bx] for step in trace.steps[:4]] == [0, 0, 7, 7]
    assert [step.registers[ip] for step in trace.steps[:3]] == [0x100, 0x103, 0x106]
    assert [step.line for step in trace.steps] == [None, 2, 3, 4, 5, 6]
    assert trace.total_steps == 5


@needs_nasm
def test_long_trace_keeps_the_start_and_the_final_state(monkeypatch):
    monkeypatch.setattr(emulator, "MAX_TRACE_STEPS", 10)
    trace = run("org 100h\nmov cx, 50\nagain: inc bx\nloop again" + EXIT).trace
    assert [step.step for step in trace.steps] == [*range(11), trace.total_steps]
    assert trace.steps[-1].registers[trace.names.index("BX")] == 50


@needs_nasm
def test_c_programs_can_be_traced():
    result = run_source('int a = 10;\nprintf("%d", a);', trace=True)
    assert result.output == "10"
    assert {step.line for step in result.trace.steps} == {None, 1, 2}
    assert "a" in result.assembly.split("\n")[next(s for s in result.trace.steps if s.line == 1).assembly_line - 1]


@needs_nasm
@pytest.mark.parametrize("code, expected", [
    ("mov al, 0x15\nadd al, 0x27\ndaa", {"AX": 0x42}),
    ("mov al, 0x42\nsub al, 0x15\ndas", {"AX": 0x27}),
    ("mov al, 7\nadd al, 8\naaa", {"AX": 0x0105}),
    ("mov ax, 0x0205\nsub al, 8\naas", {"AX": 0x0107}),
    ("mov al, 63\naam", {"AX": 0x0603}),
    ("mov ax, 0x0603\naad", {"AX": 63}),
    ("push cs\npop es\nstc\npushf\npop bx\nand bx, 1", {"BX": 1, "ES": 0x700}),
    ("mov ah, 0x41\nsahf\nlahf\nmov bl, ah", {"BX": 0x43}),
    ("mov si, d\nmov di, d+4\nmov cx, 4\ncld\nrep movsb\nmov ax, [d+4]\njmp e\nd: db 1,2,3,4,0,0,0,0\ne:", {"AX": 0x0201, "CX": 0}),
    ("mov di, d\nmov al, 3\nmov cx, 4\nrepne scasb\njmp e\nd: db 1,2,3,4\ne:", {"CX": 1}),
    ("mov si, d+2\nstd\nlodsw\njmp e\nd: dw 1,2,3\ne:", {"AX": 2}),
    ("mov bx, d\nmov al, 2\nxlatb\njmp e\nd: db 9,8,7\ne:", {"AX": 7}),
    ("push word [es:d]\npop word [d+2]\nmov ax, [cs:d+2]\njmp e\nd: dw 77,0\ne:", {"AX": 77}),
])
def test_instructions(code, expected):
    registers = registers_after(code)
    assert {name: registers[name] for name in expected} == expected


@needs_nasm
def test_input_services():
    source = "org 100h\nmov dx, buf\nmov ah, 0Ah\nint 21h\nmov ah, 8\nint 21h\nmov dl, al\nmov ah, 2\nint 21h\nmov dl, [buf+1]\nadd dl, '0'\nint 21h\nmov dl, [buf+3]\nint 21h" + EXIT + "buf: db 4, 0, 0, 0, 0, 0"
    assert run(source, "abcdef\nZ").output == "Z3b"


@needs_nasm
@pytest.mark.parametrize("source, code, line", [
    ("org 100h\nmov ax, nowhere", "ASM002", 2),
    ("org 100h\nshl ax, 4", "ASM002", 2),
    ("org 100h\nxor bx, bx\ndiv bx", "RUN001", 3),
    ("org 100h\nmov ax, 0B800h\nmov es, ax", "RUN007", 3),
    ("org 100h\nmov ax, 1", "RUN008", 2),
])
def test_errors_point_at_the_line(source, code, line):
    error = run(source).diagnostics[0]
    assert (error.code, error.line) == (code, line)


def test_repeated_string_instructions_count_towards_the_limit():
    result = emulator.execute(bytes.fromhex("B9 FF FF F3 AC"), max_instructions=1_000)  # mov cx,-1; rep lodsb
    assert result.instructions == 0xFFFF + 2
    assert [d.code for d in result.diagnostics] == ["RUN004"]


@pytest.mark.parametrize("line", [
    '%include "C:/secret.txt"', '  %define x incbin', "db %!PATH", "db 'a', %!PATH", 'x: incbin "secret"', "InCbIn 'x'",
    "[map all C:/evil.txt]", "  [ map C:/evil.txt ]", "[list -]", "org 100h][map all x", "inc\\", "db 'it\\",
    "db 1 ; fine \\", "inc\x1abin 'x'", "times 100000 db 0", "resb 2000000000",
])
def test_dangerous_source_never_reaches_nasm(monkeypatch, line):
    monkeypatch.setattr("app.compiler.assembler.assemble", lambda _: pytest.fail("NASM was started"))
    result = run(f"org 100h\n{line}\ndb 0")
    assert [(d.code, d.line) for d in result.diagnostics] == [("ASM005", 2)]


@needs_nasm
def test_harmless_lookalikes_are_allowed():
    result = run("[org 100h]\n[bits 16]\nN equ 5 ; 50% incbin %include\nmov al, '%'\nmov bx, [map]\nmov si, ';'" + EXIT + "map: dw N")
    assert result.success, result.diagnostics


@needs_nasm
def test_hints():
    assert run("nop" + EXIT).diagnostics[0].code == "ASM006"
    assert run(".model small\n.code\nmain proc\nmov dx, offset msg").diagnostics[-1].code == "ASM008"
    assert run("; only a comment").diagnostics[0].code == "ASM007"


@needs_nasm
@pytest.mark.parametrize("options", [{"filename": "a.ASM"}, {"filename": "notes.txt", "language": "asm"}])
def test_api_picks_the_language(options):
    body = client.post("/api/run", json={"source": "org 100h\nmov dl, 'A'\nmov ah, 2\nint 21h\nret", "trace": True} | options).json()
    assert body["output"] == "A" and body["trace"]["names"][0] == "AX"
