"""Recursive-descent parser: turns tokens into an AST.

Precedence, tightest first: parentheses, unary minus, * / %, + -,
< <= > >=, == !=. Assignment is a statement, not an expression.
"""

from app.compiler.ast_nodes import (
    Assignment, BinaryOp, Block, DeclarationList, Empty, Expression, For, Identifier, If, IncDec,
    IntLiteral, Printf, Program, Return, Scanf, Statement, StringLiteral, UnaryMinus, VarDeclaration, While,
)
from app.compiler.lexer import Token
from app.schemas import Diagnostic

MAX_NESTING = 50
MAX_EXPRESSION_DEPTH = 150
MAX_ERRORS = 20

BINARY_LEVELS = [{"==", "!="}, {"<", "<=", ">", ">="}, {"+", "-"}, {"*", "/", "%"}]
UNSUPPORTED_WORDS = {
    "auto", "break", "case", "char", "const", "continue", "default", "do", "double", "enum", "extern", "float",
    "goto", "long", "register", "short", "signed", "sizeof", "static", "struct", "switch", "typedef", "union",
    "unsigned", "void", "volatile",
}


class ParseError(Exception):
    """Raised after a diagnostic was recorded, to unwind to the statement loop."""


class Parser:
    def __init__(self, tokens: list[Token], source: str):
        self.tokens = tokens
        self.source = source
        self.index = 0
        self.nesting = 0
        self.diagnostics: list[Diagnostic] = []

    # --- token helpers ---

    @property
    def current(self) -> Token:
        return self.tokens[self.index]

    @property
    def previous(self) -> Token:
        return self.tokens[max(0, self.index - 1)]

    def _peek(self, ahead: int) -> Token:
        return self.tokens[min(self.index + ahead, len(self.tokens) - 1)]

    def _is(self, value: str, token: Token | None = None) -> bool:
        token = token or self.current
        return token.type in ("KEYWORD", "OP", "SYMBOL") and token.value == value

    def _advance(self) -> Token:
        token = self.current
        if token.type != "EOF":
            self.index += 1
        return token

    def _accept(self, value: str) -> bool:
        if self._is(value):
            self._advance()
            return True
        return False

    def _report(self, code: str, message: str, line: int, column: int) -> None:
        self.diagnostics.append(
            Diagnostic(severity="error", message=message, line=line, column=column, code=code, source="parser")
        )

    def _fail(self, code: str, message: str, token: Token | None = None) -> ParseError:
        token = token or self.current
        self._report(code, message, token.line, token.column)
        return ParseError()

    def _report_missing(self, code: str, message: str) -> None:
        """A missing token belongs right after the previous one, not at the next line."""
        previous = self.previous
        self._report(code, message, previous.line, previous.column + previous.end - previous.start)

    def _expect(self, value: str, code: str, context: str) -> None:
        if not self._accept(value):
            self._report_missing(code, f"Expected '{value}' {context}")
            raise ParseError()

    def _end_statement(self, context: str) -> None:
        """Report a missing ';' but keep going, so later errors are found too."""
        if self._accept(";"):
            return
        self._report_missing("PAR001", f"Expected ';' after {context}")
        if self.current.line == self.previous.line and self.current.type != "EOF":
            raise ParseError()  # leftovers on the same line would only cause noise

    def _describe(self, token: Token) -> str:
        return "end of file" if token.type == "EOF" else f"'{self.source[token.start:token.end][:30]}'"

    def _text(self, start: Token) -> str:
        return self.source[start.start:self.previous.end]

    def _enter(self) -> None:
        self.nesting += 1
        if self.nesting > MAX_NESTING:
            raise self._fail("PAR007", f"Code is nested too deeply (maximum {MAX_NESTING} levels)")

    # --- program and statements ---

    def parse(self) -> Program:
        first = self.current
        statements: list[Statement] = []
        if self._is("int") and self._peek(1).value == "main" and self._is("(", self._peek(2)):
            try:
                statements = self._main_function()
            except ParseError:
                pass
        else:
            while self.current.type != "EOF" and len(self.diagnostics) < MAX_ERRORS:
                if self._is("}"):
                    self._fail("PAR004", "Unexpected '}'")
                    self._advance()
                    continue
                self._statement_into(statements)
        return Program(first.line, first.column, statements)

    def _main_function(self) -> list[Statement]:
        for _ in range(3):  # int main (
            self._advance()
        if self.current.value == "void":
            self._advance()
        self._expect(")", "PAR002", "after 'main('; main takes no parameters")
        if not self._is("{"):
            self._report_missing("PAR004", "Expected '{' to start the body of main")
            raise ParseError()
        body = self._block()
        if self.current.type != "EOF" and not self.diagnostics:
            raise self._fail("PAR006", "Only main is supported; nothing may follow its closing brace")
        return body.statements

    def _statement_into(self, statements: list[Statement]) -> None:
        nesting, index = self.nesting, self.index
        try:
            statements.append(self._declaration() if self._is("int") else self._statement())
        except ParseError:
            self.nesting = nesting
            if self.index == index:
                self._advance()  # always make progress
            self._leave_for_header(index)
            self._synchronize()

    def _synchronize(self) -> None:
        """Skip to the next place where a statement can start."""
        while self.current.type != "EOF" and not self._is("}"):
            if self._accept(";"):
                return
            if self._is("{"):
                self._skip_block()
                return
            if self.current.line > self.previous.line and self.current.type in ("KEYWORD", "IDENT"):
                return
            self._advance()

    def _leave_for_header(self, start: int) -> None:
        """After an error inside `for (...)`, its semicolons do not end a statement."""
        if not self._is("for", self.tokens[start]) or not self._is("(", self.tokens[start + 1]):
            return
        depth = 0
        for index in range(start + 1, len(self.tokens)):
            depth += self._is("(", self.tokens[index]) - self._is(")", self.tokens[index])
            if depth == 0:
                self.index = max(self.index, index + 1)
                return

    def _skip_block(self) -> None:
        depth = 0
        while self.current.type != "EOF":
            token = self._advance()
            depth += self._is("{", token) - self._is("}", token)
            if depth == 0:
                return

    def _declaration(self) -> DeclarationList:
        start = self._advance()
        declarations = []
        while True:
            name = self.current
            if name.type != "IDENT":
                raise self._fail("PAR004", f"Expected a variable name but found {self._describe(name)}")
            self._variable()
            if self._is("("):
                raise self._fail("PAR006", "User-defined functions are not supported", name)
            initializer = self._expression() if self._accept("=") else None
            declarations.append(VarDeclaration(name.line, name.column, str(name.value), initializer))
            if not self._accept(","):
                break
        text = self._text(start)
        self._end_statement("variable declaration")
        return DeclarationList(start.line, start.column, declarations, text=text)

    def _statement(self) -> Statement:
        self._enter()
        try:
            return self._statement_inner()
        finally:
            self.nesting -= 1

    def _statement_inner(self) -> Statement:
        token = self.current
        if self._accept(";"):
            return Empty(token.line, token.column)
        if self._is("{"):
            return self._block()
        if self._is("if"):
            return self._if()
        if self._is("while"):
            return self._while()
        if self._is("for"):
            return self._for()
        if self._is("int"):
            raise self._fail("PAR004", "A declaration is not allowed here; put it inside { }")
        if self._is("else"):
            raise self._fail("PAR004", "'else' without a matching 'if'")
        if self._accept("return"):
            value = None if self._is(";") else self._expression()
            text = self._text(token)
            self._end_statement("return statement")
            return Return(token.line, token.column, value, text=text)
        if self._is("printf"):
            statement: Statement = self._printf()
            context = "printf call"
        elif self._is("scanf"):
            statement = self._scanf()
            context = "scanf call"
        else:
            statement = self._simple_statement()
            context = "statement"
        self._end_statement(context)
        return statement

    def _simple_statement(self) -> Statement:
        """An assignment, or ++/-- on a variable."""
        start = self.current
        if self.current.value in ("++", "--") and start.type == "OP":
            op = str(self._advance().value)
            target = self._variable()
            return IncDec(start.line, start.column, target, op, text=self._text(start))
        if start.type != "IDENT":
            raise self._fail("PAR004", f"Unexpected {self._describe(start)}")
        target = self._variable()
        if self.current.type == "OP" and self.current.value in ("++", "--"):
            op = str(self._advance().value)
            return IncDec(start.line, start.column, target, op, text=self._text(start))
        if self._is("("):
            raise self._fail("PAR006", f"Unsupported function '{target.name}'; only printf and scanf can be called", start)
        if not self._accept("="):
            raise self._fail("PAR004", f"Expected '=' after '{target.name}' but found {self._describe(self.current)}")
        value = self._expression()
        return Assignment(start.line, start.column, target, value, text=self._text(start))

    def _variable(self) -> Identifier:
        token = self.current
        if token.type != "IDENT":
            raise self._fail("PAR004", f"Expected a variable name but found {self._describe(token)}")
        if token.value in UNSUPPORTED_WORDS:
            raise self._fail("PAR006", f"'{token.value}' is not supported by the PEGASUS C subset")
        self._advance()
        return Identifier(token.line, token.column, str(token.value))

    def _format_string(self, function: str) -> StringLiteral:
        self._expect("(", "PAR004", f"after '{function}'")
        token = self.current
        if token.type != "STRING":
            raise self._fail("PAR004", f"The first argument of {function} must be a string literal")
        self._advance()
        return StringLiteral(token.line, token.column, str(token.value))

    def _printf(self) -> Printf:
        start = self._advance()
        format_string = self._format_string("printf")
        arguments = []
        while self._accept(","):
            arguments.append(self._expression())
        self._expect(")", "PAR002", "to close the printf call")
        return Printf(start.line, start.column, format_string, arguments, text=self._text(start))

    def _scanf(self) -> Scanf:
        start = self._advance()
        format_string = self._format_string("scanf")
        targets = []
        while self._accept(","):
            if not self._accept("&"):
                raise self._fail("PAR004", "scanf needs the address of a variable, for example &a")
            targets.append(self._variable())
        self._expect(")", "PAR002", "to close the scanf call")
        return Scanf(start.line, start.column, format_string, targets, text=self._text(start))

    def _block(self) -> Block:
        start = self._advance()
        statements: list[Statement] = []
        while self.current.type != "EOF" and not self._is("}") and len(self.diagnostics) < MAX_ERRORS:
            self._statement_into(statements)
        if not self._accept("}") and len(self.diagnostics) < MAX_ERRORS:
            self._report_missing("PAR003", f"Expected '}}' to close the block opened on line {start.line}")
            raise ParseError()
        return Block(start.line, start.column, statements)

    def _condition(self, keyword: str) -> Expression:
        self._expect("(", "PAR004", f"after '{keyword}'")
        condition = self._expression()
        self._expect(")", "PAR002", f"after the {keyword} condition")
        return condition

    def _if(self) -> If:
        start = self._advance()
        condition = self._condition("if")
        text = self._text(start)
        then_branch = self._statement()
        else_branch = self._statement() if self._accept("else") else None
        return If(start.line, start.column, condition, then_branch, else_branch, text=text)

    def _while(self) -> While:
        start = self._advance()
        condition = self._condition("while")
        text = self._text(start)
        return While(start.line, start.column, condition, self._statement(), text=text)

    def _for(self) -> For:
        start = self._advance()
        self._expect("(", "PAR004", "after 'for'")
        initializer: Statement | None = None
        if self._is("int"):
            initializer = self._declaration()
        elif not self._accept(";"):
            initializer = self._simple_statement()
            self._expect(";", "PAR001", "after the for initializer")
        condition = None if self._is(";") else self._expression()
        self._expect(";", "PAR001", "after the for condition")
        update = None if self._is(")") else self._simple_statement()
        self._expect(")", "PAR002", "after the for clauses")
        text = self._text(start)
        return For(start.line, start.column, initializer, condition, update, self._statement(), text=text)

    # --- expressions ---

    def _expression(self) -> Expression:
        expression, _ = self._binary(0)
        if self._is("="):
            raise self._fail("PAR005", "Invalid expression: '=' assigns a value; use '==' to compare")
        return expression

    def _binary(self, level: int) -> tuple[Expression, int]:
        """Returns the expression and its depth, which is limited to keep later passes safe."""
        if level == len(BINARY_LEVELS):
            return self._unary()
        left, depth = self._binary(level + 1)
        while self.current.type in ("OP", "SYMBOL") and self.current.value in BINARY_LEVELS[level]:
            operator = self._advance()
            right, right_depth = self._binary(level + 1)
            depth = max(depth, right_depth) + 1
            if depth > MAX_EXPRESSION_DEPTH:
                raise self._fail("PAR007", "Expression is too complex; split it into several statements", operator)
            left = BinaryOp(operator.line, operator.column, str(operator.value), left, right)
        return left, depth

    def _unary(self) -> tuple[Expression, int]:
        token = self.current
        self._enter()
        try:
            if self._accept("-"):
                operand, depth = self._unary()
                return UnaryMinus(token.line, token.column, operand), depth + 1
            if self._accept("("):
                expression, depth = self._binary(0)
                if self._is("="):
                    raise self._fail("PAR005", "Invalid expression: '=' assigns a value; use '==' to compare")
                self._expect(")", "PAR002", "to close the parenthesis")
                return expression, depth
        finally:
            self.nesting -= 1
        if token.type == "INT":
            self._advance()
            return IntLiteral(token.line, token.column, int(token.value)), 1
        if token.type == "IDENT":
            variable = self._variable()
            if self._is("("):
                raise self._fail("PAR006", f"Function call '{variable.name}(...)' is not supported in an expression", token)
            return variable, 1
        if token.type == "EOF" or token.value in (";", ")", "}"):
            self._report_missing("PAR005", f"Invalid expression: expected a value before {self._describe(token)}")
            raise ParseError()
        raise self._fail("PAR005", f"Invalid expression: unexpected {self._describe(token)}")


def parse(tokens: list[Token], source: str) -> tuple[Program, list[Diagnostic]]:
    parser = Parser(tokens, source)
    program = parser.parse()
    return program, parser.diagnostics
