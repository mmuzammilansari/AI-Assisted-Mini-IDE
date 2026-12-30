"""Hand-written lexer: turns C-subset source text into tokens."""

from dataclasses import dataclass

from app.schemas import Diagnostic

KEYWORDS = {"int", "printf", "scanf", "if", "else", "while", "for", "return"}
TWO_CHAR_OPERATORS = {"==", "!=", "<=", ">=", "++", "--"}
ONE_CHAR_OPERATORS = set("+-*/=<>")
SYMBOLS = set(";,(){}&%")
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "\\": "\\", '"': '"', "'": "'"}
MAX_INTEGER = 65535

DIGITS = set("0123456789")
IDENT_START = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")
IDENT_PART = IDENT_START | DIGITS


@dataclass(frozen=True)
class Token:
    type: str  # KEYWORD, IDENT, INT, STRING, OP, SYMBOL or EOF
    value: str | int
    line: int
    column: int
    start: int  # offset of the first character in the source
    end: int  # offset just past the last character


class Lexer:
    def __init__(self, source: str):
        self.source = source
        self.pos = 0
        self.line = 1
        self.column = 1
        self.tokens: list[Token] = []
        self.diagnostics: list[Diagnostic] = []

    def tokenize(self) -> tuple[list[Token], list[Diagnostic]]:
        while self.pos < len(self.source):
            char = self._peek()
            if char in " \t\r\n\f\v":
                self._advance()
            elif char == "/" and self._peek(1) == "/":
                self._skip_line()
            elif char == "/" and self._peek(1) == "*":
                self._skip_block_comment()
            elif char == "#":
                self._preprocessor()
            elif char in IDENT_START:
                self._word()
            elif char in DIGITS:
                self._number()
            elif char == '"':
                self._string()
            else:
                self._operator()
        self._add("EOF", "", self._mark())
        return self.tokens, self.diagnostics

    # --- character helpers ---

    def _peek(self, ahead: int = 0) -> str:
        index = self.pos + ahead
        return self.source[index] if index < len(self.source) else ""

    def _advance(self) -> str:
        char = self.source[self.pos]
        self.pos += 1
        if char == "\n":
            self.line += 1
            self.column = 1
        else:
            self.column += 1
        return char

    def _mark(self) -> tuple[int, int, int]:
        return self.line, self.column, self.pos

    def _add(self, kind: str, value: str | int, mark: tuple[int, int, int]) -> None:
        line, column, start = mark
        self.tokens.append(Token(kind, value, line, column, start, self.pos))

    def _error(self, code: str, message: str, mark: tuple[int, int, int]) -> None:
        self.diagnostics.append(
            Diagnostic(severity="error", message=message, line=mark[0], column=mark[1], code=code, source="lexer")
        )

    # --- token readers ---

    def _skip_line(self) -> None:
        while self._peek() not in ("", "\n"):
            self._advance()

    def _skip_block_comment(self) -> None:
        mark = self._mark()
        self._advance()
        self._advance()
        while self.pos < len(self.source):
            if self._peek() == "*" and self._peek(1) == "/":
                self._advance()
                self._advance()
                return
            self._advance()
        self._error("LEX003", "Unterminated comment: missing '*/'", mark)

    def _preprocessor(self) -> None:
        """`#include <stdio.h>` is accepted and ignored; nothing else is supported."""
        mark = self._mark()
        self._skip_line()
        directive = self.source[mark[2]:self.pos].split("//")[0].split("/*")[0]
        if "".join(directive.split()) != "#include<stdio.h>":
            self._error("LEX005", f"Unsupported preprocessor directive '{directive.strip()}'; only #include <stdio.h> is allowed", mark)

    def _word(self) -> None:
        mark = self._mark()
        while self._peek() and self._peek() in IDENT_PART:
            self._advance()
        word = self.source[mark[2]:self.pos]
        self._add("KEYWORD" if word in KEYWORDS else "IDENT", word, mark)

    def _number(self) -> None:
        mark = self._mark()
        while self._peek() and (self._peek() in IDENT_PART or self._peek() == "."):
            self._advance()
        text = self.source[mark[2]:self.pos]
        value = 0
        if not set(text) <= DIGITS:
            self._error("LEX004", f"Invalid number '{text[:30]}'; only decimal integers are supported", mark)
        elif len(text) > 1 and text[0] == "0":
            self._error("LEX004", f"Invalid number '{text[:30]}'; octal literals are not supported", mark)
        elif len(text) > 5 or int(text) > MAX_INTEGER:
            self._error("LEX004", f"Integer literal '{text[:30]}' does not fit in 16 bits (maximum {MAX_INTEGER})", mark)
        else:
            value = int(text)
        self._add("INT", value, mark)

    def _string(self) -> None:
        mark = self._mark()
        self._advance()
        chars: list[str] = []
        while True:
            char = self._peek()
            if char in ("", "\n"):
                self._error("LEX002", "Unterminated string literal", mark)
                break
            char_mark = self._mark()
            self._advance()
            if char == '"':
                break
            if char == "\\" and self._peek() not in ("", "\n"):
                escape = self._advance()
                if escape not in ESCAPES:
                    self._error("LEX006", f"Unsupported escape sequence '\\{escape}'", char_mark)
                chars.append(ESCAPES.get(escape, ""))
                continue
            try:
                char.encode("cp437")
            except UnicodeEncodeError:
                self._error("LEX001", f"Character '{char}' is not available in the DOS character set", char_mark)
            chars.append(char)
        self._add("STRING", "".join(chars), mark)

    def _operator(self) -> None:
        mark = self._mark()
        char = self._advance()
        if char + self._peek() in TWO_CHAR_OPERATORS:
            self._add("OP", char + self._advance(), mark)
        elif char in ONE_CHAR_OPERATORS:
            self._add("OP", char, mark)
        elif char in SYMBOLS:
            self._add("SYMBOL", char, mark)
        else:
            self._error("LEX001", f"Unexpected character '{char}'", mark)


def tokenize(source: str) -> tuple[list[Token], list[Diagnostic]]:
    return Lexer(source).tokenize()
