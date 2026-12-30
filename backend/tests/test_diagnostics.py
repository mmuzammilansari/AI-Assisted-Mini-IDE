"""Errors found before anything is assembled: lexer, parser and semantic analysis."""

import pytest

from app.compiler import assembler
from app.compiler.service import compile_source
from tests.conftest import needs_nasm, only_error


@pytest.fixture(autouse=True)
def nasm_must_not_run(monkeypatch, request):
    if "allow_nasm" not in request.keywords:
        monkeypatch.setattr(assembler, "assemble", lambda *_: pytest.fail("assembled a program with errors"))


@pytest.mark.parametrize("source, code, line, column, text", [
    ("int a = 10", "PAR001", 1, 11, "Expected ';' after variable declaration"),
    ('int a = 1;\nprintf("%d", a)\n', "PAR001", 2, 16, "Expected ';'"),
    ("int a = (1 + 2;", "PAR002", 1, 15, "')'"),
    ("int a = 1;\nif (a) {\n  a = 2;\n", "PAR003", 3, 9, "'}'"),
    ("int a = ;", "PAR005", 1, 8, "Invalid expression"),
    ("int a = 1 + * 2;", "PAR005", 1, 13, "Invalid expression"),
    ("int a; if (a = 1) { }", "PAR005", 1, 14, "'=='"),
    ("}", "PAR004", 1, 1, "Unexpected '}'"),
    ("else a = 1;", "PAR004", 1, 1, "'else'"),
    ("float a;", "PAR006", 1, 1, "'float' is not supported"),
    ("int f(int a) { return a; }", "PAR006", 1, 5, "functions"),
    ('puts("x");', "PAR006", 1, 1, "Unsupported function 'puts'"),
    ("while (1) { break; }", "PAR006", 1, 13, "'break'"),
    ("int a = " + "(" * 500 + "1" + ")" * 500 + ";", "PAR007", 1, 59, "nested"),
    ("int a = 1" + "+1" * 500 + ";", "PAR007", 1, 308, "complex"),
    ("int a @ 1;", "LEX001", 1, 7, "'@'"),
    ('printf("abc);', "LEX002", 1, 8, "Unterminated string"),
    ("int a;\n/* oops", "LEX003", 2, 1, "Unterminated comment"),
    ("int a = 65536;", "LEX004", 1, 9, "16 bits"),
    ("int a = 1.5;", "LEX004", 1, 9, "Invalid number"),
    ("#define X 1\nint a;", "LEX005", 1, 1, "preprocessor"),
    (r'printf("\q");', "LEX006", 1, 9, "escape"),
    ('printf("%d", x);', "SEM001", 1, 14, "Undeclared variable 'x'"),
    ("x = 1;", "SEM001", 1, 1, "Undeclared variable 'x'"),
    ("x = 1;\nint x;", "SEM001", 1, 1, "declared later, on line 2"),
    ("{ int a = 1; } a = 2;", "SEM001", 1, 16, "'a'"),
    ("int a = 10 / 0;", "SEM002", 1, 14, "Division by zero"),
    ("int a;\nint a;", "SEM003", 2, 5, "already declared on line 1"),
    ('printf("");', "SEM004", 1, 8, "empty"),
    ('printf("%f", 1);', "SEM005", 1, 8, "'%f'"),
    ('printf("100%");', "SEM005", 1, 8, "specifier"),
    ('int a; scanf("%d,", &a);', "SEM005", 1, 14, "scanf"),
    ('printf("%d %d", 1);', "SEM006", 1, 1, "needs 2"),
    ('int a; scanf("%d", a);', "PAR004", 1, 20, "address"),
])
def test_single_error(source, code, line, column, text):
    error = only_error(compile_source(source))
    assert (error.code, error.line, error.column, error.severity) == (code, line, column, "error")
    assert text in error.message


def test_several_errors_are_reported_together():
    codes = [d.code for d in compile_source("int a = ;\nint b = 2\nfoo(1);\nint c = 3;").diagnostics]
    assert codes == ["PAR005", "PAR001", "PAR006"]


def test_bad_loop_header_does_not_cascade():
    only_error(compile_source("int i;\nfor (i = 0 i < 3; i++) {\n  i = 1;\n}\ni = 2;"))


@pytest.mark.parametrize("source", ["else", "else\nelse\nif", "{", "(", "int", "for", "for (", "if (1", "}}}}", "int main(", "int main() {"])
def test_broken_input_terminates_with_errors(source):
    assert compile_source(source).diagnostics


@needs_nasm
@pytest.mark.allow_nasm
def test_large_literal_is_only_a_warning():
    result = compile_source("int a = 65535;")
    assert result.success
    assert [(d.code, d.severity) for d in result.diagnostics] == [("SEM007", "warning")]
