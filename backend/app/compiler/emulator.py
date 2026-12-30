"""A small 8086 interpreter that executes the machine code of a .COM file.

It decodes real 8086 opcodes from the binary NASM produced; it never sees the C
source or the AST. DOS services (INT 21h) are implemented at the boundary. The
program can only touch its own 64 KB array: no files, processes or network.

All segment registers are equal, as in a freshly loaded .COM program, and must
stay so: loading any other segment is an error, so addresses are plain offsets.
Unsupported opcodes stop with a diagnostic.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.compiler.codegen import Location
from app.schemas import Diagnostic, Trace, TraceStep

MEMORY_SIZE = 0x10000
LOAD_OFFSET = 0x100
MAX_INSTRUCTIONS = 5_000_000
MAX_SECONDS = 5.0
MAX_OUTPUT = 64 * 1024

AX, CX, DX, BX, SP, BP, SI, DI = range(8)
DOS_EOF = 0x1A
SEGMENT = 0x0700  # where the program is said to be loaded
SEGMENT_NAMES = ("ES", "CS", "SS", "DS")

MAX_TRACE_STEPS = 1_000
TRACE_NAMES = ["AX", "BX", "CX", "DX", "SI", "DI", "BP", "SP", "CS", "DS", "SS", "ES", "IP", "FLAGS"]
FLAG_BITS = {"CF": 0, "PF": 2, "AF": 4, "ZF": 6, "SF": 7, "IF": 9, "DF": 10, "OF": 11}


class EmulatorError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ProgramExit(Exception):
    pass


@dataclass
class ExecutionResult:
    output: str
    exit_code: int | None = None
    diagnostics: list[Diagnostic] = field(default_factory=list)
    instructions: int = 0
    trace: Trace | None = None


class CPU:
    def __init__(self, binary: bytes, stdin: str = "", max_instructions: int = MAX_INSTRUCTIONS,
                 max_seconds: float = MAX_SECONDS, max_output: int = MAX_OUTPUT):
        if len(binary) > MEMORY_SIZE - LOAD_OFFSET - 0x100:
            raise ValueError("Binary does not fit in one segment")
        self.memory = bytearray(MEMORY_SIZE)
        self.memory[LOAD_OFFSET:LOAD_OFFSET + len(binary)] = binary
        # DOS puts INT 20h at offset 0 and a zero word on the stack, so RET also exits.
        self.memory[0:2] = b"\xCD\x20"
        self.regs = [0] * 8
        self.regs[SP] = 0xFFFE
        self.ip = LOAD_OFFSET
        self.end = LOAD_OFFSET + len(binary)
        self.instruction_start = LOAD_OFFSET
        self.call_sites: list[int] = []
        self.cf = self.zf = self.sf = self.of = self.pf = self.af = self.df = False
        self.interrupts = True
        self.stdin = stdin.encode("cp437", "replace")
        self.stdin_pos = 0
        self.output = bytearray()
        self.exit_code: int | None = None
        self.count = 0
        self.max_instructions = max_instructions
        self.max_seconds = max_seconds
        self.max_output = max_output

    # --- memory and registers ---

    def _fetch8(self) -> int:
        value = self.memory[self.ip]
        self.ip = (self.ip + 1) & 0xFFFF
        return value

    def _fetch16(self) -> int:
        return self._fetch8() | self._fetch8() << 8

    def _fetch_signed8(self) -> int:
        value = self._fetch8()
        return value - 256 if value & 0x80 else value

    def _fetch(self, wide: int) -> int:
        return self._fetch16() if wide else self._fetch8()

    def _read(self, address: int, wide: int) -> int:
        value = self.memory[address]
        return value | self.memory[(address + 1) & 0xFFFF] << 8 if wide else value

    def _write(self, address: int, value: int, wide: int) -> None:
        self.memory[address] = value & 0xFF
        if wide:
            self.memory[(address + 1) & 0xFFFF] = value >> 8 & 0xFF

    def _get_reg(self, index: int, wide: int) -> int:
        if wide:
            return self.regs[index]
        value = self.regs[index & 3]
        return value >> 8 if index & 4 else value & 0xFF

    def _set_reg(self, index: int, value: int, wide: int) -> None:
        if wide:
            self.regs[index] = value & 0xFFFF
        elif index & 4:
            self.regs[index & 3] = self.regs[index & 3] & 0x00FF | (value & 0xFF) << 8
        else:
            self.regs[index & 3] = self.regs[index & 3] & 0xFF00 | value & 0xFF

    def _push(self, value: int) -> None:
        self.regs[SP] = (self.regs[SP] - 2) & 0xFFFF
        self._write(self.regs[SP], value, 1)

    def _pop(self) -> int:
        value = self._read(self.regs[SP], 1)
        self.regs[SP] = (self.regs[SP] + 2) & 0xFFFF
        return value

    def _modrm(self) -> tuple[int, int | None, int]:
        """Returns (reg field, memory address or None, rm register)."""
        byte = self._fetch8()
        mode, reg, rm = byte >> 6, byte >> 3 & 7, byte & 7
        if mode == 3:
            return reg, None, rm
        if mode == 0 and rm == 6:
            return reg, self._fetch16(), rm
        r = self.regs
        base = (r[BX] + r[SI], r[BX] + r[DI], r[BP] + r[SI], r[BP] + r[DI], r[SI], r[DI], r[BP], r[BX])[rm]
        if mode == 1:
            base += self._fetch_signed8()
        elif mode == 2:
            base += self._fetch16()
        return reg, base & 0xFFFF, rm

    def _get_rm(self, address: int | None, rm: int, wide: int) -> int:
        return self._get_reg(rm, wide) if address is None else self._read(address, wide)

    def _set_rm(self, address: int | None, rm: int, value: int, wide: int) -> None:
        if address is None:
            self._set_reg(rm, value, wide)
        else:
            self._write(address, value, wide)

    # --- arithmetic and flags ---

    def _flags(self, result: int, wide: int) -> int:
        result &= 0xFFFF if wide else 0xFF
        self.zf = result == 0
        self.sf = bool(result & (0x8000 if wide else 0x80))
        self.pf = (result & 0xFF).bit_count() % 2 == 0
        return result

    def _alu(self, op: int, a: int, b: int, wide: int) -> int:
        """ADD OR ADC SBB AND SUB XOR CMP, numbered as in the opcode."""
        sign = 0x8000 if wide else 0x80
        if op in (1, 4, 6):
            result = a | b if op == 1 else a & b if op == 4 else a ^ b
            self.cf = self.of = False
            return self._flags(result, wide)
        carry = int(self.cf) if op in (2, 3) else 0
        if op in (0, 2):
            total = a + b + carry
            self.cf = total > (0xFFFF if wide else 0xFF)
            self.of = bool(~(a ^ b) & (a ^ total) & sign)
        else:
            total = a - b - carry
            self.cf = total < 0
            self.of = bool((a ^ b) & (a ^ total) & sign)
        self.af = bool((a ^ b ^ total) & 0x10)
        return self._flags(total, wide)

    def _inc_dec(self, value: int, decrement: int, wide: int) -> int:
        carry = self.cf  # INC and DEC leave the carry flag alone
        result = self._alu(5 if decrement else 0, value, 1, wide)
        self.cf = carry
        return result

    def _shift(self, op: int, value: int, count: int, wide: int) -> int:
        bits = 16 if wide else 8
        mask, sign = (1 << bits) - 1, 1 << bits - 1
        for _ in range(count):
            old = value
            if op == 0:  # ROL
                self.cf = bool(value & sign)
                value = value << 1 & mask | self.cf
            elif op == 1:  # ROR
                self.cf = bool(value & 1)
                value = value >> 1 | (sign if self.cf else 0)
            elif op == 2:  # RCL
                carry, self.cf = self.cf, bool(value & sign)
                value = value << 1 & mask | carry
            elif op == 3:  # RCR
                carry, self.cf = self.cf, bool(value & 1)
                value = value >> 1 | (sign if carry else 0)
            elif op == 4:  # SHL
                self.cf = bool(value & sign)
                value = value << 1 & mask
            elif op in (5, 7):  # SHR, SAR
                self.cf = bool(value & 1)
                value = value >> 1 | (value & sign if op == 7 else 0)
            else:
                self._unsupported()
            self.of = bool((old ^ value) & sign)
        if count and op >= 4:
            self._flags(value, wide)
        return value

    def _multiply(self, value: int, signed: bool, wide: int) -> None:
        bits = 16 if wide else 8
        a = self._get_reg(AX, wide)
        if signed:
            a, value = self._signed(a, bits), self._signed(value, bits)
        product = a * value
        if wide:
            self.regs[AX] = product & 0xFFFF
            self.regs[DX] = product >> 16 & 0xFFFF
        else:
            self.regs[AX] = product & 0xFFFF
        low = product & (1 << bits) - 1
        self.cf = self.of = product != (self._signed(low, bits) if signed else low)

    def _divide(self, divisor: int, signed: bool, wide: int) -> None:
        bits = 16 if wide else 8
        dividend = self.regs[DX] << 16 | self.regs[AX] if wide else self.regs[AX]
        if signed:
            dividend, divisor = self._signed(dividend, bits * 2), self._signed(divisor, bits)
        if divisor == 0:
            raise EmulatorError("RUN001", "Division by zero during execution")
        quotient = abs(dividend) // abs(divisor)
        if (dividend < 0) != (divisor < 0):
            quotient = -quotient
        remainder = dividend - quotient * divisor
        # The first 8086 also faulted on exactly -32768; later CPUs, and this emulator, allow it.
        low, high = (-(1 << bits - 1), (1 << bits - 1) - 1) if signed else (0, (1 << bits) - 1)
        if not low <= quotient <= high:
            raise EmulatorError("RUN002", "Division overflow: the result does not fit in a 16-bit int")
        self._set_reg(AX, quotient, wide)
        self._set_reg(DX if wide else 4, remainder, wide)  # 4 = AH

    @staticmethod
    def _signed(value: int, bits: int) -> int:
        return value - (1 << bits) if value >> bits - 1 & 1 else value

    def _condition(self, code: int) -> bool:
        result = (
            self.of, self.cf, self.zf, self.cf or self.zf, self.sf, self.pf,
            self.sf != self.of, self.zf or self.sf != self.of,
        )[code >> 1]
        return bool(result) != bool(code & 1)

    # --- interrupts ---

    def _interrupt(self, number: int) -> None:
        if number == 0:
            raise EmulatorError("RUN001", "Division by zero during execution")
        if number == 0x20:
            self.exit_code = 0
            raise ProgramExit
        if number == 0x10 and self.regs[AX] >> 8 == 0x0E:  # BIOS teletype output
            self._print(self.regs[AX] & 0xFF)
            return
        if number != 0x21:
            raise EmulatorError("RUN007", f"Unsupported interrupt {number:02X}h")
        service = self.regs[AX] >> 8
        if service in (0x01, 0x07, 0x08) or service == 0x06 and self.regs[DX] & 0xFF == 0xFF:
            self.zf = False
            self._set_reg(AX, self._read_stdin(), 0)
        elif service in (0x02, 0x06):
            self._print(self.regs[DX] & 0xFF)
        elif service == 0x09:
            address = self.regs[DX]
            for _ in range(MEMORY_SIZE):
                if self.memory[address] == ord("$"):
                    return
                self._print(self.memory[address])
                address = (address + 1) & 0xFFFF
            raise EmulatorError("RUN007", "String printed with INT 21h/09h has no '$' terminator")
        elif service == 0x0A:
            self._read_line(self.regs[DX])
        elif service == 0x4C:
            self.exit_code = self.regs[AX] & 0xFF
            raise ProgramExit
        else:
            raise EmulatorError("RUN007", f"Unsupported DOS service INT 21h, AH={service:02X}h")

    def _print(self, byte: int) -> None:
        if len(self.output) >= self.max_output:
            raise EmulatorError("RUN006", f"Output limit of {self.max_output} characters exceeded")
        self.output.append(byte)

    def _read_stdin(self) -> int:
        """End of input is reported once as Ctrl+Z, as DOS does; asking again is an error."""
        position = self.stdin_pos
        self.stdin_pos += 1
        if position < len(self.stdin):
            return self.stdin[position]
        if position == len(self.stdin):
            return DOS_EOF
        raise EmulatorError("RUN003", "The program asked for more input than was provided")

    def _read_line(self, buffer: int) -> None:
        """INT 21h/0Ah: buffer holds its size, then receives the length, the text and a CR."""
        size, text = self.memory[buffer], bytearray()
        while True:
            byte = self._read_stdin()
            if byte == 10 or byte == DOS_EOF:
                break
            if byte != 13 and len(text) < size - 1:  # DOS ignores what does not fit
                text.append(byte)
        for index, byte in enumerate((len(text), *text, 13) if size else ()):
            self._write(buffer + 1 + index & 0xFFFF, byte, 0)

    # --- execution ---

    def flags_word(self) -> int:
        bits = {"CF": self.cf, "PF": self.pf, "AF": self.af, "ZF": self.zf, "SF": self.sf,
                "IF": self.interrupts, "DF": self.df, "OF": self.of}
        return 0xF002 | sum(1 << FLAG_BITS[name] for name, value in bits.items() if value)

    def _set_flags(self, word: int) -> None:
        self.cf, self.pf, self.af, self.zf, self.sf, self.interrupts, self.df, self.of = (
            bool(word >> bit & 1) for bit in FLAG_BITS.values())

    def snapshot(self) -> list[int]:
        """Register values in the order of TRACE_NAMES."""
        r = self.regs
        return [r[AX], r[BX], r[CX], r[DX], r[SI], r[DI], r[BP], r[SP], *[SEGMENT] * 4, self.ip, self.flags_word()]

    def run(self, after_step: Callable[[], None] | None = None) -> None:
        """Run until the program exits; raises EmulatorError on any failure."""
        deadline = time.monotonic() + self.max_seconds
        next_check = 0
        try:
            while True:
                if self.count >= self.max_instructions:
                    raise EmulatorError(
                        "RUN004", f"Execution stopped after {self.max_instructions} instructions (infinite loop?)")
                if self.count >= next_check:
                    next_check = self.count + 0x400
                    if time.monotonic() > deadline:
                        raise EmulatorError("RUN005", f"Execution stopped after {self.max_seconds:g} seconds (infinite loop?)")
                self.count += 1
                self._step()
                if after_step:
                    after_step()
        except ProgramExit:
            if after_step:
                after_step()

    def _unsupported(self) -> None:
        opcode = self.memory[self.instruction_start]
        raise EmulatorError("RUN007", f"Unsupported instruction {opcode:02X}h at address {self.instruction_start:04X}h")

    def _jump(self, offset: int) -> None:
        self.ip = (self.ip + offset) & 0xFFFF

    def _call(self, target: int) -> None:
        self.call_sites.append(self.instruction_start)
        self._push(self.ip)
        self.ip = target

    def _step(self) -> None:
        if self.ip >= self.end or 0 < self.ip < LOAD_OFFSET:
            raise EmulatorError(
                "RUN008", "Execution left the program. End it with 'mov ax, 4C00h' and 'int 21h', and keep data after that")
        self.instruction_start = self.ip
        op = self._fetch8()
        while op in (0x26, 0x2E, 0x36, 0x3E):  # segment overrides: every segment is the same
            op = self._fetch8()
        wide = op & 1
        if op < 0x40 and op & 7 < 6:
            self._step_alu(op, wide)
        elif 0x40 <= op < 0x50:
            self.regs[op & 7] = self._inc_dec(self.regs[op & 7], op & 8, 1)
        elif 0x50 <= op < 0x58:
            self._push(self.regs[op & 7] - (2 if op & 7 == SP else 0) & 0xFFFF)  # the 8086 pushes the new SP
        elif 0x58 <= op < 0x60:
            self.regs[op & 7] = self._pop()
        elif 0x70 <= op < 0x80:
            offset = self._fetch_signed8()
            if self._condition(op & 0xF):
                self._jump(offset)
        elif 0x80 <= op < 0x84:
            reg, address, rm = self._modrm()
            value = self._fetch_signed8() & 0xFFFF if op == 0x83 else self._fetch(wide)
            result = self._alu(reg, self._get_rm(address, rm, wide), value, wide)
            if reg != 7:
                self._set_rm(address, rm, result, wide)
        elif 0x84 <= op < 0x88:
            reg, address, rm = self._modrm()
            left, right = self._get_rm(address, rm, wide), self._get_reg(reg, wide)
            if op < 0x86:
                self._alu(4, left, right, wide)
            else:
                self._set_rm(address, rm, right, wide)
                self._set_reg(reg, left, wide)
        elif 0x88 <= op < 0x8C:
            reg, address, rm = self._modrm()
            if op & 2:
                self._set_reg(reg, self._get_rm(address, rm, wide), wide)
            else:
                self._set_rm(address, rm, self._get_reg(reg, wide), wide)
        elif 0x90 <= op < 0x98:  # XCHG AX, reg (90h is NOP)
            self.regs[AX], self.regs[op & 7] = self.regs[op & 7], self.regs[AX]
        elif 0xA0 <= op < 0xA4:
            address = self._fetch16()
            if op & 2:
                self._write(address, self._get_reg(AX, wide), wide)
            else:
                self._set_reg(AX, self._read(address, wide), wide)
        elif 0xB0 <= op < 0xC0:
            wide = op >> 3 & 1
            self._set_reg(op & 7, self._fetch(wide), wide)
        elif 0xD0 <= op < 0xD4:
            reg, address, rm = self._modrm()
            count = self.regs[CX] & 0xFF if op & 2 else 1
            self._set_rm(address, rm, self._shift(reg, self._get_rm(address, rm, wide), count, wide), wide)
        elif 0xE0 <= op < 0xE4:
            offset = self._fetch_signed8()
            if op != 0xE3:
                self.regs[CX] = (self.regs[CX] - 1) & 0xFFFF
            taken = self.regs[CX] == 0 if op == 0xE3 else self.regs[CX] != 0 and (op == 0xE2 or self.zf == bool(op & 1))
            if taken:
                self._jump(offset)
        elif op in (0xF6, 0xF7):
            self._step_group3(wide)
        elif op in (0xFE, 0xFF):
            self._step_group5(wide)
        else:
            self._step_misc(op, wide)

    def _step_alu(self, op: int, wide: int) -> None:
        operation, form = op >> 3, op & 7
        if form >= 4:  # accumulator, immediate
            result = self._alu(operation, self._get_reg(AX, wide), self._fetch(wide), wide)
            if operation != 7:
                self._set_reg(AX, result, wide)
            return
        reg, address, rm = self._modrm()
        left, right = self._get_rm(address, rm, wide), self._get_reg(reg, wide)
        if form & 2:
            left, right = right, left
        result = self._alu(operation, left, right, wide)
        if operation == 7:
            return
        if form & 2:
            self._set_reg(reg, result, wide)
        else:
            self._set_rm(address, rm, result, wide)

    def _step_group3(self, wide: int) -> None:
        reg, address, rm = self._modrm()
        value = self._get_rm(address, rm, wide)
        if reg == 0:  # TEST
            self._alu(4, value, self._fetch(wide), wide)
        elif reg == 2:  # NOT
            self._set_rm(address, rm, ~value, wide)
        elif reg == 3:  # NEG
            self._set_rm(address, rm, self._alu(5, 0, value, wide), wide)
        elif reg in (4, 5):
            self._multiply(value, reg == 5, wide)
        elif reg in (6, 7):
            self._divide(value, reg == 7, wide)
        else:
            self._unsupported()

    def _step_group5(self, wide: int) -> None:
        reg, address, rm = self._modrm()
        value = self._get_rm(address, rm, wide)
        if reg in (0, 1):
            self._set_rm(address, rm, self._inc_dec(value, reg, wide), wide)
        elif wide and reg == 2:
            self._call(value)
        elif wide and reg == 4:
            self.ip = value
        elif wide and reg == 6:
            self._push(value)
        else:
            self._unsupported()

    def _step_misc(self, op: int, wide: int) -> None:
        if op == 0x8D:  # LEA
            reg, address, _ = self._modrm()
            if address is None:
                self._unsupported()
            self.regs[reg] = address
        elif op == 0x98:  # CBW
            self.regs[AX] = self._signed(self.regs[AX] & 0xFF, 8) & 0xFFFF
        elif op == 0x99:  # CWD
            self.regs[DX] = 0xFFFF if self.regs[AX] & 0x8000 else 0
        elif op in (0xA8, 0xA9):
            self._alu(4, self._get_reg(AX, wide), self._fetch(wide), wide)
        elif op in (0xC2, 0xC3):  # RET
            extra = self._fetch16() if op == 0xC2 else 0
            self.ip = self._pop()
            self.regs[SP] = (self.regs[SP] + extra) & 0xFFFF
            if self.call_sites:
                self.call_sites.pop()
        elif op in (0xC6, 0xC7):
            _, address, rm = self._modrm()
            self._set_rm(address, rm, self._fetch(wide), wide)
        elif op == 0xCD:
            self._interrupt(self._fetch8())
        elif op == 0xE8:
            offset = self._fetch16()
            self._call((self.ip + offset) & 0xFFFF)
        elif op == 0xE9:
            self._jump(self._fetch16())
        elif op == 0xEB:
            self._jump(self._fetch_signed8())
        elif op == 0xF5:
            self.cf = not self.cf
        elif op in (0xF8, 0xF9):
            self.cf = bool(op & 1)
        elif op in (0xFA, 0xFB):
            self.interrupts = bool(op & 1)
        elif op in (0xFC, 0xFD):
            self.df = bool(op & 1)
        elif op in (0x06, 0x0E, 0x16, 0x1E):  # PUSH segment
            self._push(SEGMENT)
        elif op in (0x07, 0x17, 0x1F):  # POP segment
            self._load_segment(op >> 3, self._pop())
        elif op == 0x8C:
            _, address, rm = self._modrm()
            self._set_rm(address, rm, SEGMENT, 1)
        elif op == 0x8E:
            reg, address, rm = self._modrm()
            self._load_segment(reg & 3, self._get_rm(address, rm, 1))
        elif op == 0x8F:
            value = self._pop()
            _, address, rm = self._modrm()
            self._set_rm(address, rm, value, 1)
        elif op == 0x9C:
            self._push(self.flags_word())
        elif op == 0x9D:
            self._set_flags(self._pop())
        elif op == 0x9E:  # SAHF changes only the low flags
            self._set_flags(self.flags_word() & 0xFF00 | self.regs[AX] >> 8)
        elif op == 0x9F:
            self._set_reg(4, self.flags_word() & 0xFF, 0)
        elif op == 0xD7:  # XLAT
            self._set_reg(AX, self.memory[self.regs[BX] + (self.regs[AX] & 0xFF) & 0xFFFF], 0)
        elif op in (0x27, 0x2F, 0x37, 0x3F, 0xD4, 0xD5):
            self._adjust(op)
        elif op in STRING_OPS:
            self._string(op, wide)
        elif op in (0xF2, 0xF3):
            self._repeat(op & 1)
        else:
            self._unsupported()


    def _load_segment(self, index: int, value: int) -> None:
        if index == 1:
            self._unsupported()
        if value != SEGMENT:
            raise EmulatorError("RUN007", (
                f"{SEGMENT_NAMES[index]} cannot be set to {value:04X}h: a .COM program here has one segment, "
                f"{SEGMENT:04X}h, already in every segment register"))

    def _adjust(self, op: int) -> None:
        """DAA, DAS, AAA, AAS, AAM and AAD."""
        al, ah = self.regs[AX] & 0xFF, self.regs[AX] >> 8
        if op in (0xD4, 0xD5):
            base = self._fetch8()
            if op == 0xD4 and base == 0:
                raise EmulatorError("RUN001", "Division by zero during execution")
            ah, al = divmod(al, base) if op == 0xD4 else (0, ah * base + al & 0xFF)
            self._flags(al, 0)
        else:
            sign = -1 if op & 8 else 1
            low = self.af or al & 0xF > 9
            if op < 0x30:  # packed decimal
                high = self.cf or al > 0x99
                al = self._flags(al + sign * (6 * low + 0x60 * high), 0)
                self.af, self.cf = low, high
            else:
                ah = ah + sign * low & 0xFF
                al = al + sign * 6 * low & 0xF
                self.af = self.cf = low
        self.regs[AX] = ah << 8 | al

    def _string(self, op: int, wide: int) -> None:
        r, step = self.regs, (2 if wide else 1) * (-1 if self.df else 1)
        kind = op & 0xFE
        source = self._read(r[SI], wide) if kind in (0xA4, 0xA6, 0xAC) else self._get_reg(AX, wide)
        if kind in (0xA4, 0xAA):
            self._write(r[DI], source, wide)
        elif kind == 0xAC:
            self._set_reg(AX, source, wide)
        else:  # CMPS and SCAS
            self._alu(7, source, self._read(r[DI], wide), wide)
        if kind in (0xA4, 0xA6, 0xAC):
            r[SI] = r[SI] + step & 0xFFFF
        if kind != 0xAC:
            r[DI] = r[DI] + step & 0xFFFF

    def _repeat(self, while_equal: int) -> None:
        op = self._fetch8()
        while op in (0x26, 0x2E, 0x36, 0x3E):
            op = self._fetch8()
        if op not in STRING_OPS:
            self._unsupported()
        compares = op & 0xFE in (0xA6, 0xAE)
        while self.regs[CX]:
            self.regs[CX] -= 1
            self.count += 1  # so that the instruction limit covers repeats
            self._string(op, op & 1)
            if compares and self.zf != bool(while_equal):
                break


STRING_OPS = frozenset((0xA4, 0xA5, 0xA6, 0xA7, 0xAA, 0xAB, 0xAC, 0xAD, 0xAE, 0xAF))


class _Tracer:
    """Records the registers after each of the first instructions, and the final state."""

    def __init__(self, cpu: CPU, address_map: dict[int, Location], line_map: dict[int, int]):
        self.cpu, self.address_map, self.line_map = cpu, address_map, line_map
        self.steps = [TraceStep(step=0, registers=cpu.snapshot())]
        self.total = 0
        self.line: int | None = None

    def record(self) -> None:
        self.total += 1
        if self.total <= MAX_TRACE_STEPS:
            self.steps.append(self._step())

    def _step(self) -> TraceStep:
        location = _locate(self.cpu, self.address_map)
        self.line = location[0] if location else self.line
        return TraceStep(step=self.total, line=self.line, assembly_line=self.line_map.get(self.cpu.instruction_start),
                         registers=self.cpu.snapshot())

    def result(self) -> Trace:
        if self.total > MAX_TRACE_STEPS:
            self.steps.append(self._step())
        return Trace(names=TRACE_NAMES, flag_bits=FLAG_BITS, steps=self.steps, total_steps=self.total)


def _locate(cpu: CPU, address_map: dict[int, Location]) -> Location | None:
    """Inside a library routine, the closest call site in user code is the useful location."""
    if cpu.instruction_start in address_map:
        return address_map[cpu.instruction_start]
    return next((address_map[site] for site in reversed(cpu.call_sites) if site in address_map), None)


def execute(binary: bytes, stdin: str = "", address_map: dict[int, Location] | None = None,
            line_map: dict[int, int] | None = None, trace: bool = False, **limits) -> ExecutionResult:
    """Run a .COM binary. Failures become diagnostics; output so far is kept."""
    cpu = CPU(binary, stdin, **limits)
    address_map = address_map or {}
    tracer = _Tracer(cpu, address_map, line_map or {}) if trace else None
    diagnostics = []
    try:
        cpu.run(tracer.record if tracer else None)
    except EmulatorError as error:
        line, column = _locate(cpu, address_map) or (1, 1)
        diagnostics.append(Diagnostic(
            severity="error", message=error.message, line=line, column=column, code=error.code, source="emulator"
        ))
    output = cpu.output.decode("cp437").replace("\r\n", "\n")
    return ExecutionResult(output, cpu.exit_code, diagnostics, cpu.count, tracer.result() if tracer else None)
