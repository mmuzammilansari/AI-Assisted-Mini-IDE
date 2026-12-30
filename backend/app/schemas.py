"""Request and response models: the contract between the backend and the IDE."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

MAX_SOURCE = 20_000
MAX_ASSEMBLY = 200_000
MAX_PROMPT = 4_000

Severity = Literal["error", "warning", "information"]
Language = Literal["c", "asm"]
ASSEMBLY_EXTENSIONS = (".asm", ".s", ".nasm")


class Diagnostic(BaseModel):
    severity: Severity
    message: str
    line: int
    column: int
    code: str
    source: str


class CompileRequest(BaseModel):
    source: str = Field(max_length=MAX_SOURCE)
    filename: str = Field(default="main.c", max_length=255)
    # Left out, the file extension decides.
    language: Language | None = None

    @field_validator("source")
    @classmethod
    def source_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Source code must not be empty")
        return value

    @property
    def source_language(self) -> Language:
        return self.language or ("asm" if self.filename.lower().endswith(ASSEMBLY_EXTENSIONS) else "c")


class RunRequest(CompileRequest):
    stdin: str = Field(default="", max_length=10_000)
    trace: bool = False


class CompileResponse(BaseModel):
    success: bool
    assembly: str = ""
    diagnostics: list[Diagnostic] = []
    stage: str
    binary_base64: str = ""
    duration_ms: int = 0


class TraceStep(BaseModel):
    """The CPU right after one instruction. Step 0 is the state before the first one."""

    step: int
    line: int | None = None  # line in the user's file
    assembly_line: int | None = None  # line in `RunResponse.assembly`
    registers: list[int]  # in the order of Trace.names


class Trace(BaseModel):
    names: list[str]
    flag_bits: dict[str, int]
    steps: list[TraceStep]
    total_steps: int  # larger than the last recorded index when the middle was left out


class RunResponse(BaseModel):
    success: bool
    output: str = ""
    assembly: str = ""
    diagnostics: list[Diagnostic] = []
    exit_code: int | None = None
    stage: str
    duration_ms: int = 0
    trace: Trace | None = None


# --- AI assistant -----------------------------------------------------------


class AIDiagnostic(BaseModel):
    """A diagnostic sent back by the IDE; only the message is essential."""

    message: str = Field(max_length=1_000)
    line: int = 1
    column: int = 1
    code: str = Field(default="", max_length=40)
    severity: Severity = "error"


class ExplainErrorRequest(BaseModel):
    source: str = Field(max_length=MAX_SOURCE)
    assembly: str = Field(default="", max_length=MAX_ASSEMBLY)
    diagnostic: AIDiagnostic
    language: Language = "c"


class ExplainErrorResponse(BaseModel):
    answer: str
    suggested_fix: str
    diagnostic_code: str


class ExplainAssemblyRequest(BaseModel):
    source: str = Field(max_length=MAX_SOURCE)
    assembly: str = Field(min_length=1, max_length=MAX_ASSEMBLY)
    language: Language = "c"


class AssemblyLine(BaseModel):
    line_number: int
    assembly: str
    explanation: str


class ExplainAssemblyResponse(BaseModel):
    answer: str
    lines: list[AssemblyLine]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=20_000)


class ChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT)
    source: str = Field(default="", max_length=MAX_SOURCE)
    assembly: str = Field(default="", max_length=MAX_ASSEMBLY)
    diagnostics: list[AIDiagnostic] = Field(default=[], max_length=50)
    # Optional earlier turns, so follow-up questions make sense.
    history: list[ChatTurn] = Field(default=[], max_length=20)
    language: Language = "c"


class ChatResponse(BaseModel):
    answer: str


class SuggestRequest(BaseModel):
    source_before_cursor: str = Field(max_length=MAX_SOURCE)
    source_after_cursor: str = Field(default="", max_length=MAX_SOURCE)
    line: int
    column: int
    language: Language = "c"


class SuggestResponse(BaseModel):
    suggestion: str
    display_text: str
    insert_text: str
