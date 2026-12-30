"""Checks hand-written NASM source before it reaches NASM.

NASM can read and write any file through %include, incbin and [map ...], and can
read environment variables through %!NAME. User code gets none of that, so the
whole preprocessor is off limits and only harmless [directives] pass.
"""

import re

from app.compiler.codegen import GeneratedCode
from app.schemas import Diagnostic

STRING = re.compile(r"'[^']*'?|\"[^\"]*\"?|`(?:\\.|[^`\\])*`?")
ALLOWED_DIRECTIVE = re.compile(r"\s*\[\s*(?:org|bits|cpu|section|segment)\b[^\[\]]*\]\s*$", re.IGNORECASE)
BRACKETLESS_DIRECTIVE = re.compile(r"\s*(?:org|bits|cpu|section|segment|absolute|global|extern|default)\b.*[\[\]]", re.IGNORECASE)
SECTION = re.compile(r"\s*\[?\s*(?:section|segment)\s+([.\w]+)", re.IGNORECASE)
HUGE_COUNT = re.compile(r"\b(?:times|res[bwdq]|alignb?)\s+(\d{5,})\b", re.IGNORECASE)
MASM = re.compile(r"^\s*\.(?:model|stack|data|code)\b|\boffset\b|\bptr\b|\bproc\b|\bendp\b|@data", re.IGNORECASE | re.MULTILINE)
MASM_HINT = (
    "This looks like MASM/TASM/emu8086 syntax. PEGASUS uses NASM: start with 'org 100h', drop .model/.data/.code, "
    "write 'mov dx, msg' instead of 'offset msg', and '[x]' to read the variable x."
)


def code_only(line: str) -> str:
    """The line without its comment and with every string blanked, so columns stay the same."""
    result, position = [], 0
    while position < len(line):
        if line[position] == ";":
            break
        string = STRING.match(line, position)
        if string:
            result.append(" " * len(string.group()))
            position = string.end()
        else:
            result.append(line[position])
            position += 1
    return "".join(result)


def _diagnostic(severity: str, code: str, message: str, line: int = 1, column: int = 1) -> Diagnostic:
    return Diagnostic(severity=severity, message=message, line=line, column=column, code=code, source="assembler")


def _forbidden(line: str, code: str) -> tuple[int, str] | None:
    """(column, message) of the first thing in the line that user code may not do."""
    if control := re.search(r"[\x00-\x08\x0b-\x1f\x7f]", line):
        return control.start(), "Invalid control character"
    if line.rstrip().endswith("\\"):
        return len(line.rstrip()) - 1, "Line continuation with '\\' is not supported"
    if "%" in code:
        return code.index("%"), "NASM preprocessor directives such as %include, %macro and %define are not supported. Use EQU for constants"
    if incbin := re.search(r"\bincbin\b", code, re.IGNORECASE):
        return incbin.start(), "INCBIN is not supported: programs cannot read files"
    if (code.lstrip().startswith("[") and not ALLOWED_DIRECTIVE.match(code)) or BRACKETLESS_DIRECTIVE.match(code):
        return len(code) - len(code.lstrip()), "This assembler directive is not supported"
    if (count := HUGE_COUNT.search(code)) and int(count.group(1)) > 0xFFFF:
        return count.start(1), "This does not fit in the 64 KB of a .COM program"
    return None


def prepare(source: str) -> tuple[GeneratedCode, list[Diagnostic]]:
    """Source ready for the assembler, plus diagnostics. Errors mean it must not be assembled."""
    diagnostics: list[Diagnostic] = []
    source_map = {}
    has_org = has_code = False
    in_text = True
    for number, line in enumerate(source.split("\n"), 1):
        code = code_only(line)
        if problem := _forbidden(line, code):
            diagnostics.append(_diagnostic("error", "ASM005", problem[1], number, problem[0] + 1))
        has_org = has_org or bool(re.match(r"\s*\[?\s*org\b", code, re.IGNORECASE))
        has_code = has_code or bool(code.strip())
        if section := SECTION.match(code):
            in_text = section.group(1).lower() == ".text"
        if in_text:  # NASM's listing restarts at offset 0 in other sections
            source_map[number] = (number, len(line) - len(line.lstrip()) + 1)
    if not has_code:
        diagnostics.append(_diagnostic("error", "ASM007", "The program contains no instructions"))
    elif not has_org:
        diagnostics.append(_diagnostic(
            "warning", "ASM006", "'org 100h' is missing, so the addresses of labels and variables will be wrong"))
    return GeneratedCode(source, source_map, hand_written=True), diagnostics


def looks_like_masm(source: str) -> bool:
    return bool(MASM.search("\n".join(code_only(line) for line in source.split("\n"))))


def masm_hint() -> Diagnostic:
    return _diagnostic("information", "ASM008", MASM_HINT)
