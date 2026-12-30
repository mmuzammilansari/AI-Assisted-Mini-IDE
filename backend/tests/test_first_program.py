"""The mandatory end-to-end example, checked stage by stage."""

from app.compiler import assembler, codegen, emulator, lexer, parser, semantic
from app.compiler.service import run_source
from tests.conftest import needs_nasm

SOURCE = 'int a = 10;\nint b = 20;\nprintf("%d", a + b);'


def front_end():
    tokens, errors = lexer.tokenize(SOURCE)
    assert errors == []
    program, errors = parser.parse(tokens, SOURCE)
    assert errors == []
    symbols, errors = semantic.analyze(program)
    assert errors == []
    return codegen.generate(program, symbols)


def test_generated_assembly():
    assembly = front_end().assembly
    assert "org 100h" in assembly
    assert "mov word [a], 10" in assembly
    assert "mov word [b], 20" in assembly
    assert "a: dw 0" in assembly and "b: dw 0" in assembly
    assert "; line 3: printf" in assembly
    assert "mov ax, 4c00h" in assembly


@needs_nasm
def test_each_backend_stage():
    assembled = assembler.assemble(front_end())
    assert assembled.diagnostics == []
    assert assembled.binary[:2] == b"\xC7\x06"  # mov word [address], imm16
    result = emulator.execute(assembled.binary)
    assert (result.output, result.exit_code, result.diagnostics) == ("30", 0, [])


@needs_nasm
def test_end_to_end():
    result = run_source(SOURCE)
    assert result.success
    assert result.output == "30"
    assert result.exit_code == 0
    assert result.diagnostics == []
    assert result.stage == "executed"
