"""Semantic analysis: resolves variables and validates printf/scanf and division."""

import re

from app.compiler.ast_nodes import (
    Assignment, BinaryOp, Block, DeclarationList, Expression, For, Identifier, If, IncDec, IntLiteral, Node,
    Printf, Program, Return, Scanf, Statement, Symbol, UnaryMinus, VarDeclaration, While,
)
from app.schemas import Diagnostic, Severity

FORMAT_SPECIFIER = re.compile(r"%[-+ #0-9.*]*(?:hh|h|ll|l|L|z|j|t)?(.?)", re.DOTALL)


def split_format(text: str) -> list[str]:
    """Split a printf format into literal text and '%d' items ('%%' becomes '%')."""
    parts = re.split(r"(%[di%])", text)
    result: list[str] = []
    for part in parts:
        if part in ("%d", "%i"):
            result.append("%d")
        elif part:
            literal = "%" if part == "%%" else part
            if result and result[-1] != "%d":
                result[-1] += literal
            else:
                result.append(literal)
    return result


class SemanticAnalyzer:
    def __init__(self) -> None:
        self.scopes: list[dict[str, Symbol]] = [{}]
        self.symbols: list[Symbol] = []
        self.undeclared: list[tuple[Identifier, Diagnostic]] = []
        self.diagnostics: list[Diagnostic] = []

    def analyze(self, program: Program) -> None:
        for statement in program.statements:
            self._statement(statement)
        for identifier, diagnostic in self.undeclared:
            later = next((s for s in self.symbols if s.name == identifier.name
                          and (s.line, s.column) > (identifier.line, identifier.column)), None)
            if later:
                diagnostic.message += f" (it is declared later, on line {later.line})"

    def _report(self, code: str, message: str, node: Node, severity: Severity = "error") -> Diagnostic:
        diagnostic = Diagnostic(
            severity=severity, message=message, line=node.line, column=node.column, code=code, source="semantic"
        )
        self.diagnostics.append(diagnostic)
        return diagnostic

    # --- statements ---

    def _statement(self, node: Statement | None) -> None:
        match node:
            case DeclarationList():
                for declaration in node.declarations:
                    self._declare(declaration)
            case Assignment():
                self._resolve(node.target)
                self._expression(node.value)
            case IncDec():
                self._resolve(node.target)
            case Printf():
                self._printf(node)
            case Scanf():
                self._scanf(node)
            case Block():
                self.scopes.append({})
                for statement in node.statements:
                    self._statement(statement)
                self.scopes.pop()
            case If():
                self._expression(node.condition)
                self._statement(node.then_branch)
                self._statement(node.else_branch)
            case While():
                self._expression(node.condition)
                self._statement(node.body)
            case For():
                self.scopes.append({})
                self._statement(node.initializer)
                if node.condition:
                    self._expression(node.condition)
                self._statement(node.update)
                self._statement(node.body)
                self.scopes.pop()
            case Return(value=Expression() as value):
                self._expression(value)

    def _declare(self, node: VarDeclaration) -> None:
        if node.initializer:
            self._expression(node.initializer)
        existing = self.scopes[-1].get(node.name)
        if existing:
            self._report("SEM003", f"Variable '{node.name}' is already declared on line {existing.line}", node)
            return
        node.symbol = Symbol(node.name, node.line, node.column)
        self.scopes[-1][node.name] = node.symbol
        self.symbols.append(node.symbol)

    def _printf(self, node: Printf) -> None:
        for argument in node.arguments:
            self._expression(argument)
        if not node.format.value:
            self._report("SEM004", "printf format string is empty", node.format)
            return
        if self._check_specifiers(node, "printf"):
            self._check_count(node, "printf", split_format(node.format.value).count("%d"), len(node.arguments))

    def _scanf(self, node: Scanf) -> None:
        for target in node.targets:
            self._resolve(target)
        if not self._check_specifiers(node, "scanf"):
            return
        specifiers = re.findall(r"%[di]", node.format.value)
        if not specifiers or re.sub(r"%[di]|\s", "", node.format.value):
            self._report("SEM005", "scanf supports only %d, optionally separated by spaces", node.format)
            return
        self._check_count(node, "scanf", len(specifiers), len(node.targets))

    def _check_specifiers(self, node: Printf | Scanf, function: str) -> bool:
        for match in FORMAT_SPECIFIER.finditer(node.format.value):
            if match.group() not in ("%d", "%i", "%%"):
                self._report(
                    "SEM005", f"Unsupported {function} format specifier '{match.group()}'; only %d is supported", node.format
                )
                return False
        return True

    def _check_count(self, node: Statement, function: str, expected: int, actual: int) -> None:
        if expected != actual:
            self._report("SEM006", f"{function} format needs {expected} argument(s) but {actual} given", node)

    # --- expressions ---

    def _resolve(self, node: Identifier) -> None:
        for scope in reversed(self.scopes):
            if node.name in scope:
                node.symbol = scope[node.name]
                return
        self.undeclared.append((node, self._report("SEM001", f"Undeclared variable '{node.name}'", node)))

    def _expression(self, node: Expression) -> None:
        match node:
            case IntLiteral():
                if node.value > 32767:
                    self._report(
                        "SEM007", f"{node.value} does not fit in a signed 16-bit int; it is stored as {node.value - 65536}",
                        node, "warning",
                    )
            case Identifier():
                self._resolve(node)
            case UnaryMinus(operand=IntLiteral(value=32768)):
                pass  # -32768 is a valid int
            case UnaryMinus():
                self._expression(node.operand)
            case BinaryOp():
                self._expression(node.left)
                self._expression(node.right)
                if node.op in ("/", "%") and isinstance(node.right, IntLiteral) and node.right.value == 0:
                    self._report("SEM002", "Division by zero", node.right)


def analyze(program: Program) -> tuple[list[Symbol], list[Diagnostic]]:
    analyzer = SemanticAnalyzer()
    analyzer.analyze(program)
    return analyzer.symbols, analyzer.diagnostics
