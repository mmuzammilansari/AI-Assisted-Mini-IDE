"""Execution limits and instruction behaviour, tested on raw machine code."""

import pytest

from app.compiler.emulator import AX, BX, CX, DX, SP, CPU, EmulatorError, execute

EXIT = bytes.fromhex("B8 00 4C CD 21")


def run_cpu(code: str) -> CPU:
    cpu = CPU(bytes.fromhex(code) + EXIT)
    cpu.run()
    return cpu


@pytest.mark.parametrize("code, limits, error", [
    ("EB FE", {"max_instructions": 1000}, "RUN004"),
    ("EB FE", {"max_seconds": 0.05}, "RUN005"),
    ("B2 41 B4 02 CD 21 EB FC", {"max_output": 10}, "RUN006"),
    ("0F FF", {}, "RUN007"),
    ("B4 3D CD 21", {}, "RUN007"),  # open file: not provided
    ("CD 13", {}, "RUN007"),  # BIOS disk access: not provided
])
def test_limits_and_unsupported_operations(code, limits, error):
    result = execute(bytes.fromhex(code), **limits)
    assert [d.code for d in result.diagnostics] == [error]
    assert len(result.output) <= 10


def test_dos_services():
    # mov ah,1; int 21h; mov dl,al; mov ah,2; int 21h; mov dx,0113h; mov ah,9; int 21h; exit; 'hi$'
    code = bytes.fromhex("B4 01 CD 21 88 C2 B4 02 CD 21 BA 13 01 B4 09 CD 21 CD 20") + b"hi$"
    result = execute(code, stdin="Z")
    assert (result.output, result.exit_code) == ("Zhi", 0)


def test_exit_code_and_plain_ret():
    assert execute(bytes.fromhex("B8 2A 4C CD 21")).exit_code == 42
    assert execute(bytes.fromhex("C3")).exit_code == 0


def test_stack_and_call():
    # mov ax,1234h; push ax; pop bx; call +1; nop(skipped by layout) ; then exit
    cpu = run_cpu("B8 34 12 50 5B")
    assert (cpu.regs[BX], cpu.regs[SP]) == (0x1234, 0xFFFE)


@pytest.mark.parametrize("code, register, expected", [
    ("B8 FF 7F 05 01 00 89 C3", BX, 0x8000),  # add wraps
    ("BB 05 00 83 EB 07", BX, 0xFFFE),  # sub with sign-extended imm8
    ("B8 F9 FF 99", DX, 0xFFFF),  # cwd
    ("B0 80 98 89 C3", BX, 0xFF80),  # cbw
    ("B8 F9 FF BB 03 00 99 F7 FB 89 C1", CX, 0xFFFE),  # -7 / 3 = -2
    ("B1 04 BB 01 00 D3 E3", BX, 0x0010),  # shl bx,cl
    ("BB 00 80 D1 FB", BX, 0xC000),  # sar bx,1
    ("BB 34 12 86 DF", BX, 0x3412),  # xchg bl,bh
    ("B9 03 00 BB 00 00 43 E2 FD", BX, 3),  # loop
    ("BB 00 02 C7 47 05 CD AB 8B 57 05", DX, 0xABCD),  # [bx+disp8]
    ("BB 10 00 8D 5F F0", BX, 0),  # lea bx,[bx-16]
])
def test_instructions(code, register, expected):
    assert run_cpu(code).regs[register] == expected


def test_division_by_zero_trap():
    with pytest.raises(EmulatorError) as error:
        run_cpu("31 DB F7 FB")
    assert error.value.code == "RUN001"
    assert AX == 0
