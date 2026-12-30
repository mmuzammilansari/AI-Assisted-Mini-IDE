"""Generates NASM-compatible 8086 assembly for a .COM program.

Expressions are evaluated in AX; BX, CX, DX and the stack are scratch.
Every int is a signed 16-bit word, so arithmetic wraps modulo 65536.
Labels made by the compiler contain a '.', which no C identifier can, so they
never clash with user variables.
"""

from dataclasses import dataclass, field

from app.compiler.ast_nodes import (
    Assignment, BinaryOp, Block, DeclarationList, Expression, For, Identifier, If, IncDec, IntLiteral, Node,
    Printf, Program, Return, Scanf, Statement, Symbol, UnaryMinus, While,
)
from app.compiler.nasm_reserved import is_reserved
from app.compiler.semantic import split_format

Location = tuple[int, int]

COMPARISONS = {"==": "je", "!=": "jne", "<": "jl", "<=": "jle", ">": "jg", ">=": "jge"}
ROUTINES = {"start", "print_int", "print_newline", "read_int", "read_char"}

PRINT_INT = """\
; print_int: prints the signed 16-bit integer in AX
print_int:
    test ax, ax
    jns .positive
    push ax
    mov dl, '-'
    mov ah, 02h
    int 21h
    pop ax
    neg ax                  ; -32768 stays 8000h, which is 32768 unsigned
.positive:
    mov bx, 10
    xor cx, cx              ; CX counts the digits
.next_digit:
    xor dx, dx
    div bx                  ; AX = quotient, DX = next digit
    push dx
    inc cx
    test ax, ax
    jnz .next_digit
.print_digit:
    pop dx                  ; digits come back most significant first
    add dl, '0'
    mov ah, 02h
    int 21h
    loop .print_digit
    ret
"""

PRINT_NEWLINE = """\
; print_newline: prints CR LF
print_newline:
    mov ah, 02h
    mov dl, 13
    int 21h
    mov dl, 10
    int 21h
    ret
"""

READ_INT = """\
; read_int: reads a signed decimal integer into AX
; carry flag set = the next character is not part of a number
read_int:
    xor bx, bx              ; BX = value
    xor cx, cx              ; CL = 1 if negative, CH = 1 once a digit was read
.skip_blanks:
    call read_char
    cmp al, ' '
    je .skip_blanks
    cmp al, 9
    je .skip_blanks
    cmp al, 10
    je .skip_blanks
    cmp al, 13
    je .skip_blanks
    cmp al, 1Ah             ; end of input: ask again
    je .skip_blanks
    cmp al, '+'
    je .next_char
    cmp al, '-'
    jne .check_digit
    mov cl, 1
.next_char:
    call read_char
.check_digit:
    cmp al, '0'
    jb .finish
    cmp al, '9'
    ja .finish
    sub al, '0'
    mov ch, 1
    xor ah, ah
    push ax
    mov ax, 10
    mul bx                  ; value = value * 10 + digit
    pop bx
    add bx, ax
    jmp .next_char
.finish:
    mov [pending.char], al  ; keep the delimiter for the next read
    test ch, ch
    jz .invalid
    mov ax, bx
    test cl, cl
    jz .done
    neg ax
.done:
    clc
    ret
.invalid:
    stc
    ret

; read_char: next input character in AL (a kept character comes first)
read_char:
    xor al, al
    xchg al, [pending.char]
    test al, al
    jnz .done
    mov ah, 01h
    int 21h
.done:
    ret
"""


@dataclass
class GeneratedCode:
    assembly: str
    # Assembly line number (1-based) -> source line and column.
    source_map: dict[int, Location] = field(default_factory=dict)
    hand_written: bool = False  # the user wrote this assembly, so its lines are the source lines


class CodeGenerator:
    def __init__(self, symbols: list[Symbol]):
        self.lines: list[str] = []
        self.source_map: dict[int, Location] = {}
        self.location: Location | None = None
        self.strings: dict[bytes, str] = {}
        self.counter = 0
        self.uses: set[str] = set()
        self.symbols = symbols
        self.labels = self._assign_labels(symbols)

    @staticmethod
    def _assign_labels(symbols: list[Symbol]) -> dict[int, str]:
        """Variables keep their C name unless NASM reserves it or it is already taken."""
        labels: dict[int, str] = {}
        taken: dict[str, int] = {}
        for symbol in symbols:
            count = taken[symbol.name] = taken.get(symbol.name, 0) + 1
            if count > 1:
                label = f"{symbol.name}.{count}"
            elif is_reserved(symbol.name) or symbol.name in ROUTINES:
                label = f"{symbol.name}.var"
            else:
                label = symbol.name
            labels[id(symbol)] = label
        return labels

    # --- output helpers ---

    def _raw(self, line: str) -> None:
        self.lines.append(line)

    def _emit(self, instruction: str, node: Node | None = None) -> None:
        self.lines.append(f"    {instruction}")
        location = (node.line, node.column) if node else self.location
        if location:
            self.source_map[len(self.lines)] = location

    def _new_label(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}.{self.counter}"

    def _begin(self, node: Statement) -> None:
        self.location = (node.line, node.column)
        excerpt = " ".join(node.text.split()).encode("ascii", "replace").decode()[:80]
        # A trailing backslash would make NASM join the next line to the comment.
        self._raw(f"\n    ; line {node.line}: {excerpt}".rstrip("\\"))
        self.lines[-1:] = self.lines[-1].split("\n")

    def _memory(self, node: Identifier) -> str:
        return f"[{self.labels[id(node.symbol)]}]"

    # --- program ---

    def generate(self, program: Program) -> GeneratedCode:
        for line in (
            "; Generated by the PEGASUS C subset compiler",
            "; NASM syntax: nasm -f bin main.asm -o main.com",
            "cpu 8086",
            "org 100h",
            "",
            "start:",
        ):
            self._raw(line)
        for statement in program.statements:
            self._statement(statement)
        if not (program.statements and isinstance(program.statements[-1], Return)):
            self.location = None
            self._raw("")
            self._raw("    ; exit to DOS with code 0")
            self._emit("mov ax, 4c00h")
            self._emit("int 21h")
        for name, routine in (("print_int", PRINT_INT), ("print_newline", PRINT_NEWLINE), ("read_int", READ_INT)):
            if name in self.uses:
                self._raw("")
                self.lines.extend(routine.rstrip("\n").split("\n"))
        self._data()
        return GeneratedCode("\n".join(self.lines) + "\n", self.source_map)

    def _data(self) -> None:
        if not (self.symbols or self.strings or "read_int" in self.uses):
            return
        self._raw("")
        self._raw("; --- data ---")
        for symbol in self.symbols:
            self._raw(f"{self.labels[id(symbol)]}: dw 0")
        for data, label in self.strings.items():
            self._raw(f"{label}: db {self._db_operands(data)}")
        if "read_int" in self.uses:
            self._raw("pending.char: db 0")

    @staticmethod
    def _db_operands(data: bytes) -> str:
        """Render bytes as quoted text where printable and numbers elsewhere, '$'-terminated."""
        operands: list[str] = []
        text = ""
        for byte in data + b"$":
            if 32 <= byte < 127 and byte != ord("'"):
                text += chr(byte)
                continue
            if text:
                operands.append(f"'{text}'")
                text = ""
            operands.append(str(byte))
        if text:
            operands.append(f"'{text}'")
        return ", ".join(operands)

    # --- statements ---

    def _statement(self, node: Statement) -> None:
        match node:
            case DeclarationList():
                self._begin(node)
                for declaration in node.declarations:
                    if declaration.initializer:
                        self._store(f"[{self.labels[id(declaration.symbol)]}]", declaration.initializer)
            case Assignment():
                self._begin(node)
                self._store(self._memory(node.target), node.value)
            case IncDec():
                self._begin(node)
                self._emit(f"{'inc' if node.op == '++' else 'dec'} word {self._memory(node.target)}")
            case Printf():
                self._begin(node)
                self._printf(node)
            case Scanf():
                self._begin(node)
                self._scanf(node)
            case Block():
                for statement in node.statements:
                    self._statement(statement)
            case If():
                self._if(node)
            case While():
                self._while(node)
            case For():
                self._for(node)
            case Return():
                self._begin(node)
                self._return(node)

    def _store(self, target: str, value: Expression) -> None:
        constant = self._constant(value)
        if constant is not None:
            self._emit(f"mov word {target}, {constant}")
        else:
            self._expression(value)
            self._emit(f"mov {target}, ax")

    def _return(self, node: Return) -> None:
        constant = self._constant(node.value) if node.value else 0
        if constant is not None:
            self._emit(f"mov ax, 4c{constant & 0xFF:02x}h")
        else:
            self._expression(node.value)
            self._emit("mov ah, 4ch             ; exit code is the low byte in AL")
        self._emit("int 21h")

    def _printf(self, node: Printf) -> None:
        arguments = list(node.arguments)
        # Arguments that may fail are all computed before anything is printed.
        precompute = any(self._may_fail(argument) for argument in arguments)
        if precompute:
            for argument in reversed(arguments):
                self._expression(argument)
                self._emit("push ax")
        for part in split_format(node.format.value):
            if part != "%d":
                self._print_text(part)
                continue
            argument = arguments.pop(0)
            if precompute:
                self._emit("pop ax")
            else:
                self._expression(argument)
            self.uses.add("print_int")
            self._emit("call print_int")

    def _print_text(self, text: str) -> None:
        # DOS function 09h stops at '$', so dollar signs are printed one by one.
        for index, chunk in enumerate(text.split("$")):
            if index:
                self._emit("mov dl, '$'")
                self._emit("mov ah, 02h")
                self._emit("int 21h")
            if chunk == "\n":
                self.uses.add("print_newline")
                self._emit("call print_newline")
            elif chunk:
                data = chunk.replace("\n", "\r\n").encode("cp437")
                label = self.strings.setdefault(data, f"str.{len(self.strings) + 1}")
                self._emit(f"mov dx, {label}")
                self._emit("mov ah, 09h")
                self._emit("int 21h")

    def _scanf(self, node: Scanf) -> None:
        self.uses.add("read_int")
        done = self._new_label("scan_done")
        for target in node.targets:
            self._emit("call read_int")
            self._emit(f"jc {done}              ; not a number: leave the variable unchanged")
            self._emit(f"mov {self._memory(target)}, ax")
        self._raw(f"{done}:")

    def _if(self, node: If) -> None:
        otherwise, end = self._new_label("else"), self._new_label("endif")
        self._begin(node)
        self._jump_if_false(node.condition, otherwise)
        self._statement(node.then_branch)
        if node.else_branch:
            self._emit(f"jmp {end}")
        self._raw(f"{otherwise}:")
        if node.else_branch:
            self._statement(node.else_branch)
            self._raw(f"{end}:")

    def _while(self, node: While) -> None:
        loop, end = self._new_label("while"), self._new_label("endwhile")
        self._begin(node)
        self._raw(f"{loop}:")
        self._jump_if_false(node.condition, end)
        self._statement(node.body)
        self._emit(f"jmp {loop}")
        self._raw(f"{end}:")

    def _for(self, node: For) -> None:
        loop, end = self._new_label("for"), self._new_label("endfor")
        self._begin(node)
        if node.initializer:
            self._statement(node.initializer)
        self._raw(f"{loop}:")
        if node.condition:
            self.location = (node.condition.line, node.condition.column)
            self._jump_if_false(node.condition, end)
        self._statement(node.body)
        if node.update:
            self._statement(node.update)
        self._emit(f"jmp {loop}")
        self._raw(f"{end}:")

    # --- expressions ---

    @staticmethod
    def _constant(node: Expression) -> int | None:
        """Signed value of a literal or a negated literal."""
        if isinstance(node, IntLiteral):
            value = node.value
        elif isinstance(node, UnaryMinus) and isinstance(node.operand, IntLiteral):
            value = -node.operand.value
        else:
            return None
        return (value + 32768) % 65536 - 32768

    def _operand(self, node: Expression) -> str | None:
        """The node as a direct instruction operand, or None if it must be computed."""
        if isinstance(node, Identifier):
            return self._memory(node)
        constant = self._constant(node)
        return None if constant is None else str(constant)

    def _may_fail(self, node: Expression) -> bool:
        if isinstance(node, BinaryOp):
            return node.op in ("/", "%") or self._may_fail(node.left) or self._may_fail(node.right)
        return isinstance(node, UnaryMinus) and self._may_fail(node.operand)

    def _expression(self, node: Expression) -> None:
        """Leave the value of the expression in AX."""
        operand = self._operand(node)
        if operand is not None:
            self._emit(f"mov ax, {operand}")
        elif isinstance(node, UnaryMinus):
            self._expression(node.operand)
            self._emit("neg ax")
        elif isinstance(node, BinaryOp):
            if node.op in COMPARISONS:
                done = self._new_label("compare")
                self._compare(node)
                self._emit("mov ax, 1               ; mov does not change the flags")
                self._emit(f"{COMPARISONS[node.op]} {done}")
                self._emit("mov ax, 0")
                self._raw(f"{done}:")
            else:
                self._arithmetic(node)

    def _load_operands(self, node: BinaryOp) -> str:
        """Left value in AX; returns the right operand (memory, constant or BX)."""
        operand = self._operand(node.right)
        if operand is not None:
            self._expression(node.left)
            return operand
        self._expression(node.right)
        if self._operand(node.left) is not None:
            self._emit("mov bx, ax")
            self._expression(node.left)
        else:
            self._emit("push ax")
            self._expression(node.left)
            self._emit("pop bx")
        return "bx"

    def _arithmetic(self, node: BinaryOp) -> None:
        right = self._load_operands(node)
        if node.op in "+-":
            self._emit(f"{'add' if node.op == '+' else 'sub'} ax, {right}")
            return
        if right != "bx":
            self._emit(f"mov bx, {right}")
        if node.op == "*":
            self._emit("imul bx                 ; low 16 bits of the product stay in AX")
            return
        if self._constant(node.right) is None:
            divisor_ok = self._new_label("divide")
            self._emit("test bx, bx", node.right)
            self._emit(f"jnz {divisor_ok}")
            self._emit("int 0                   ; divide error: the divisor is zero", node.right)
            self._raw(f"{divisor_ok}:")
        self._emit("cwd                     ; sign-extend AX into DX:AX")
        self._emit("idiv bx", node.right)
        if node.op == "%":
            self._emit("mov ax, dx              ; the remainder")

    def _compare(self, node: BinaryOp) -> None:
        right = self._load_operands(node)
        self._emit(f"cmp ax, {right}")

    def _jump_if_false(self, condition: Expression, target: str) -> None:
        """8086 conditional jumps reach only 127 bytes, so jump over a near jmp."""
        body = self._new_label("true")
        if isinstance(condition, BinaryOp) and condition.op in COMPARISONS:
            self._compare(condition)
            self._emit(f"{COMPARISONS[condition.op]} {body}")
        else:
            self._expression(condition)
            self._emit("test ax, ax")
            self._emit(f"jnz {body}")
        self._emit(f"jmp {target}")
        self._raw(f"{body}:")


def generate(program: Program, symbols: list[Symbol]) -> GeneratedCode:
    return CodeGenerator(symbols).generate(program)
