"""AST node classes. Every node keeps the line and column it came from."""

from dataclasses import dataclass, field


@dataclass
class Symbol:
    """One declared variable. Shadowed names get separate symbols."""

    name: str
    line: int
    column: int


@dataclass
class Node:
    line: int
    column: int


# --- expressions ---


@dataclass
class Expression(Node):
    pass


@dataclass
class IntLiteral(Expression):
    value: int


@dataclass
class Identifier(Expression):
    name: str
    symbol: Symbol | None = None  # filled in by semantic analysis


@dataclass
class UnaryMinus(Expression):
    operand: Expression


@dataclass
class BinaryOp(Expression):
    """Arithmetic (+ - * / %) or comparison (== != < <= > >=)."""

    op: str
    left: Expression
    right: Expression


# --- statements ---


@dataclass
class Statement(Node):
    text: str = field(default="", kw_only=True)  # source excerpt, used for assembly comments


@dataclass
class VarDeclaration(Statement):
    name: str
    initializer: Expression | None = None
    symbol: Symbol | None = None


@dataclass
class DeclarationList(Statement):
    """`int a = 1, b;` - one declaration per declarator."""

    declarations: list[VarDeclaration]


@dataclass
class Assignment(Statement):
    target: Identifier
    value: Expression


@dataclass
class IncDec(Statement):
    target: Identifier
    op: str  # "++" or "--"


@dataclass
class StringLiteral(Node):
    value: str


@dataclass
class Printf(Statement):
    format: StringLiteral
    arguments: list[Expression]


@dataclass
class Scanf(Statement):
    format: StringLiteral
    targets: list[Identifier]


@dataclass
class Block(Statement):
    statements: list[Statement]


@dataclass
class If(Statement):
    condition: Expression
    then_branch: Statement
    else_branch: Statement | None = None


@dataclass
class While(Statement):
    condition: Expression
    body: Statement


@dataclass
class For(Statement):
    initializer: Statement | None
    condition: Expression | None
    update: Statement | None
    body: Statement


@dataclass
class Return(Statement):
    value: Expression | None = None


@dataclass
class Empty(Statement):
    pass


@dataclass
class Program(Node):
    statements: list[Statement]
