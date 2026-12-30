"""Programs run through the whole pipeline."""

import pytest

from app.compiler.service import run_source
from tests.conftest import needs_nasm, only_error, output_of

pytestmark = needs_nasm


def show(expression: str) -> str:
    return output_of(f'int a = 7; int b = 3; int n = -7; int z = 0; printf("%d", {expression});')


@pytest.mark.parametrize("source, expected", [
    ('int a = (10 + 20) * 2; printf("%d", a);', "60"),
    ('int a = 10 + 20 * 2; printf("%d", a);', "50"),
    ('int a = -10; printf("%d", a);', "-10"),
    ('int a = 10; a = a + 5; printf("%d", a);', "15"),
    ('printf("Value = %d", 30);', "Value = 30"),
    ('printf("%d + %d = %d\\n", 1, 2, 1 + 2);', "1 + 2 = 3\n"),
    ('printf("a\\tb\\\\ \\"q\\" it\'s 100%% $5 $\\n\\n");', 'a\tb\\ "q" it\'s 100% $5 $\n\n'),
    ('printf("caf\u00e9");', "caf\u00e9"),
    ('int a = 1; { int a = 2; printf("%d", a); } printf("%d", a);', "21"),
    ('int a = 5; a++; ++a; a--; --a; a++; printf("%d", a);', "6"),
    ('int a = 1; // note \\\nprintf("%d", a); /* end */', "1"),
    ('#include <stdio.h>\r\nint main(void) {\r\n  printf("hi");\r\n  return 0;\r\n}\r\n', "hi"),
    (";", ""),
])
def test_output(source, expected):
    assert output_of(source) == expected


@pytest.mark.parametrize("expression, expected", [
    ("a - b - 1", 3), ("a - (b - 1)", 5), ("a / b", 2), ("a % b", 1), ("n / b", -2), ("n % b", -1), ("n * b", -21),
    ("a * b + a * b", 42), ("(a + b) * (a - b)", 40), ("100 / (a + b) / 2", 5), ("-(a + b)", -10), ("- -a", 7),
    ("32767 + 1", -32768), ("-32768", -32768), ("-32768 / 1", -32768), ("a == 7", 1), ("a != 7", 0),
    ("n < b", 1), ("n > b", 0), ("a <= 7", 1), ("a >= 8", 0), ("(a < b) + (b < a) * 5", 5), ("a < b == z", 1),
])
def test_expressions(expression, expected):
    assert show(expression) == str(expected)


@pytest.mark.parametrize("a, b", [(5, 5), (-1, 1), (1, -1), (-32768, 32767), (32767, -32768)])
def test_signed_comparisons(a, b):
    source = f"int a = {a}; int b = {b};" + "".join(
        f'if (a {op} b) {{ printf("1"); }} else {{ printf("0"); }}' for op in ("==", "!=", "<", "<=", ">", ">="))
    assert output_of(source) == "".join(str(int(x)) for x in (a == b, a != b, a < b, a <= b, a > b, a >= b))


@pytest.mark.parametrize("name", ["ax", "AL", "add", "loop", "byte", "section", "db", "at", "print_int", "start", "r8", "st0", "__LINE__", "dup"])
def test_variable_names_that_mean_something_to_nasm(name):
    assert output_of(f'int {name} = 4; {name} = {name} + 1; {name}++; printf("%d", {name} * 2);') == "12"


def test_if_else_chain():
    source = """
    int n;
    for (n = 1; n <= 4; n++) {
        if (n == 1) printf("one ");
        else if (n == 2) printf("two ");
        else { if (n > 3) printf("big "); else printf("three "); }
    }"""
    assert output_of(source) == "one two three big "


def test_while_with_a_body_longer_than_a_short_jump():
    body = 'printf("%d,", i * 2 + 1);' * 40
    assert output_of(f"int i = 0; while (i < 3) {{ {body} i++; }}") == "1," * 40 + "3," * 40 + "5," * 40


def test_nested_for_loops():
    source = 'for (int i = 1; i <= 3; i++) { for (int j = 1; j <= 3; j++) printf("%d ", i * j); printf("\\n"); }'
    assert output_of(source) == "1 2 3 \n2 4 6 \n3 6 9 \n"


def test_for_without_clauses_and_return_code():
    result = run_source("int i; for (;;) { i++; if (i == 9) return i; }")
    assert (result.success, result.exit_code) == (True, 9)


@pytest.mark.parametrize("stdin, expected", [
    ("20 30", "20,30"), ("20\n30\n", "20,30"), ("  -5\r\n+7", "-5,7"), ("3 x", "3,0"), ("12-4", "12,-4"),
])
def test_scanf(stdin, expected):
    assert output_of('int a; int b; scanf("%d", &a); scanf("%d", &b); printf("%d,%d", a, b);', stdin) == expected


def test_scanf_with_two_targets():
    assert output_of('int a, b; scanf("%d %d", &a, &b); printf("%d", a - b);', "9 4") == "5"


def test_scanf_without_input_points_at_the_call():
    error = only_error(run_source('int a;\n  scanf("%d", &a);'))
    assert (error.code, error.line, error.column) == ("RUN003", 2, 3)


@pytest.mark.parametrize("operator", ["/", "%"])
def test_runtime_division_by_zero(operator):
    result = run_source(f'int a = 10;\nint b = 0;\nprintf("before ");\nif (a > 1) {{\n  a = a {operator} b;\n}}')
    error = only_error(result)
    assert (error.code, error.line, error.column) == ("RUN001", 5, 11)
    assert error.message == "Division by zero during execution"
    assert result.output == "before "
    assert result.assembly


def test_printf_arguments_are_computed_before_printing():
    assert run_source('int z; printf("x %d", 1 / z);').output == ""


def test_division_overflow():
    assert only_error(run_source("int a = -32768; int b = -1; a = a / b;")).code == "RUN002"


def test_starter_project_program():
    source = """#include <stdio.h>

int main() {
    int a, b, sum, i;

    printf("Enter first number: ");
    scanf("%d", &a);

    printf("Enter second number: ");
    scanf("%d", &b);

    sum = a + b;
    printf("Sum = %d\\n", sum);

    if (sum > 50) {
        printf("Sum is greater than 50\\n");
    } else {
        printf("Sum is less or equal to 50\\n");
    }

    for (i = 1; i <= 5; i++) {
        printf("Count: %d\\n", i);
    }

    return 0;
}"""
    expected = "Enter first number: Enter second number: Sum = 50\nSum is less or equal to 50\n"
    assert output_of(source, "20 30") == expected + "".join(f"Count: {i}\n" for i in range(1, 6))
