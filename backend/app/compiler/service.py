"""Runs the pipeline: lexer -> parser -> semantic -> codegen -> NASM -> emulator.

Hand-written assembly skips the C stages and starts at NASM.
"""

import base64
import time
from dataclasses import dataclass, field

from app.compiler import asm_source, assembler, codegen, emulator, lexer, parser, semantic
from app.compiler.codegen import Location
from app.schemas import CompileResponse, Diagnostic, Language, RunResponse


@dataclass
class Compilation:
    stage: str
    success: bool = False
    assembly: str = ""
    binary: bytes = b""
    diagnostics: list[Diagnostic] = field(default_factory=list)
    address_map: dict[int, Location] = field(default_factory=dict)
    line_map: dict[int, int] = field(default_factory=dict)


def has_errors(diagnostics: list[Diagnostic]) -> bool:
    return any(item.severity == "error" for item in diagnostics)


def build(source: str, language: Language = "c") -> Compilation:
    """Turn source into a .COM binary, stopping at the first stage with errors."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    if language == "asm":
        return _build_assembly(source)
    tokens, diagnostics = lexer.tokenize(source)
    if has_errors(diagnostics):
        return Compilation("lexer", diagnostics=diagnostics)

    program, diagnostics = parser.parse(tokens, source)
    if has_errors(diagnostics):
        return Compilation("parser", diagnostics=diagnostics)

    symbols, diagnostics = semantic.analyze(program)
    if has_errors(diagnostics):
        return Compilation("semantic", diagnostics=diagnostics)

    generated = codegen.generate(program, symbols)
    result = assembler.assemble(generated)
    diagnostics = diagnostics + result.diagnostics  # keep semantic warnings
    if has_errors(diagnostics):
        return Compilation("assembler", assembly=generated.assembly, diagnostics=diagnostics)
    return Compilation(
        "assembled", True, generated.assembly, result.binary, diagnostics, result.address_map, result.line_map)


def _build_assembly(source: str) -> Compilation:
    prepared, diagnostics = asm_source.prepare(source)
    if has_errors(diagnostics):
        return Compilation("assembler", assembly=source, diagnostics=diagnostics)
    result = assembler.assemble(prepared)
    diagnostics = result.diagnostics + diagnostics
    if has_errors(diagnostics):
        if asm_source.looks_like_masm(source):
            diagnostics.append(asm_source.masm_hint())
        return Compilation("assembler", assembly=source, diagnostics=diagnostics)
    return Compilation("assembled", True, source, result.binary, diagnostics, result.address_map, result.line_map)


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def compile_source(source: str, language: Language = "c") -> CompileResponse:
    started = time.perf_counter()
    result = build(source, language)
    return CompileResponse(
        success=result.success,
        assembly=result.assembly,
        diagnostics=result.diagnostics,
        stage=result.stage,
        binary_base64=base64.b64encode(result.binary).decode("ascii"),
        duration_ms=_elapsed_ms(started),
    )


def run_source(source: str, stdin: str = "", language: Language = "c", trace: bool = False) -> RunResponse:
    started = time.perf_counter()
    result = build(source, language)
    if not result.success:
        return RunResponse(
            success=False, assembly=result.assembly, diagnostics=result.diagnostics,
            stage=result.stage, duration_ms=_elapsed_ms(started),
        )
    execution = emulator.execute(result.binary, stdin, result.address_map, result.line_map, trace)
    success = not execution.diagnostics
    return RunResponse(
        success=success,
        output=execution.output,
        assembly=result.assembly,
        diagnostics=result.diagnostics + execution.diagnostics,
        exit_code=execution.exit_code,
        stage="executed" if success else "execution",
        trace=execution.trace,
        duration_ms=_elapsed_ms(started),
    )
