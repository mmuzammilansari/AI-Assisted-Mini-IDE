import pytest

from app.compiler import assembler
from app.compiler.service import run_source

needs_nasm = pytest.mark.skipif(assembler.find_nasm() is None, reason="NASM is not installed")


def output_of(source: str, stdin: str = "") -> str:
    """Run a program that must succeed and return what it printed."""
    result = run_source(source, stdin)
    assert result.success, result.diagnostics
    return result.output


def only_error(result):
    """The single diagnostic of a result that must have failed."""
    assert not result.success
    assert len(result.diagnostics) == 1, result.diagnostics
    return result.diagnostics[0]
