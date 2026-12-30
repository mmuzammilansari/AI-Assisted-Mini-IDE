# PEGASUS backend

A FastAPI service that compiles a small C subset to 8086 assembly, or takes assembly you write yourself, assembles it with NASM into a `.COM` binary, and runs that binary in an 8086 emulator. It also hosts the optional AI assistant.

## Setup

You need Python 3.11 or newer and NASM.

### 1. Install NASM

| System | Command |
| --- | --- |
| Windows | `winget install NASM.NASM` |
| Ubuntu / Debian | `sudo apt install nasm` |
| macOS | `brew install nasm` |

The backend looks for NASM in this order: the `NASM_PATH` variable (full path to the executable), then `PATH`, then the folders the Windows installer uses. Without NASM the API still works, but returns diagnostic `ASM001` with the generated assembly.

### 2. Create a virtual environment and install requirements

macOS / Linux:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows PowerShell:

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Start the server

```bash
uvicorn app.main:app --reload --port 8000
```

Interactive API documentation is at http://localhost:8000/docs.

### 4. Run the tests

```bash
python -m pytest
```

Tests that need NASM are skipped if it is not installed. The AI tests use a stand-in client and never use the network.

## Environment variables

All are optional.

| Variable | Purpose |
| --- | --- |
| `NASM_PATH` | Full path to the NASM executable |
| `GROQ_API_KEY` | Enables the AI assistant. Stays on the backend; never sent to the browser |
| `GROQ_MODEL` | Groq model for the assistant (default `openai/gpt-oss-120b`) |
| `GROQ_SUGGEST_MODEL` | Groq model for inline suggestions (default `openai/gpt-oss-20b`) |
| `PEGASUS_ALLOWED_ORIGINS` | Comma-separated browser origins (default `http://localhost:5173,http://127.0.0.1:5173`) |

Set them in the terminal, or copy `.env.example` to `.env` in this folder and fill it in. Git ignores `.env`. Restart the backend after a change.

Get a key at https://console.groq.com/keys. Groq limits requests and tokens per model, and small plans have low limits. With a key set, inline suggestions send a request each time you pause while typing in a C or assembly file; they use a separate model so that they do not use up the assistant's quota. The default models support Groq's strict structured outputs; a replacement must too.

## How the pipeline works

```text
C source -> lexer -> parser -> AST -> semantic analysis -> code generator -> NASM -> .COM binary -> 8086 emulator -> output
```

| File | Role |
| --- | --- |
| `app/main.py` | API routes, CORS, validation (400) and internal error (500) handling |
| `app/schemas.py` | Request and response shapes, size limits |
| `app/ai.py` | AI endpoints and the prompt that defines the C subset |
| `app/compiler/service.py` | Runs the stages in order and stops at the first one with errors |
| `app/compiler/lexer.py` | Characters to tokens with line and column |
| `app/compiler/parser.py` | Recursive-descent parser; recovers after an error to report several at once |
| `app/compiler/ast_nodes.py` | AST classes |
| `app/compiler/semantic.py` | Scopes, symbol table, printf/scanf formats, division by literal zero |
| `app/compiler/codegen.py` | AST to NASM assembly, plus an assembly line to source line map |
| `app/compiler/nasm_reserved.py` | Names such as `ax` that cannot be used directly as variable labels |
| `app/compiler/asm_source.py` | Checks hand-written assembly and blocks anything that could reach files |
| `app/compiler/assembler.py` | Runs NASM with fixed arguments in a temporary folder |
| `app/compiler/emulator.py` | Decodes and executes the 8086 machine code; implements DOS services; records the register trace |

A `.asm` file skips the C stages and starts at NASM. With `trace`, the emulator also records the registers after each instruction.

The emulator reads only the bytes NASM produced, loaded at offset 100h of its own 64 KB memory. It never evaluates the C source.

## Supported C

- `int` variables, signed 16-bit; `int a = 1, b;` and shadowing in nested blocks
- `+ - * / %`, unary minus, parentheses, `== != < <= > >=`
- assignment, and `i++ i-- ++i --i`, as statements
- `printf` with `%d` and `%%`, any number of arguments
- `scanf` with `%d` and `&variable`
- `if` / `else`, `while`, `for`, nested blocks, `return`, comments
- `#include <stdio.h>` and `int main()` are accepted but optional

Not supported: other types, arrays, pointers, user-defined functions, `&& || !`, `+=`, `break`, `continue`, `switch`, and the rest of the C library. These produce a diagnostic.

Behaviour to know about:

- Results wrap at 16 bits: `32767 + 1` is `-32768`. Literals from 32768 to 65535 wrap too, with a warning.
- Uninitialized variables start at 0.
- As in C, `scanf` leaves the variable unchanged if the input is not a number.
- `scanf` input is sent with the run, not typed interactively, and is not echoed in the output.

## Supported assembly

Files ending in `.asm`, `.nasm` or `.s` are NASM source for a `.COM` program:

- Start with `org 100h`; end with `mov ax, 4C00h` and `int 21h`; put data after the code or in `section .data`.
- Original 8086 instructions only: `shl ax, 4` and `push 5` need a newer CPU and are rejected. Far calls, ports and `iret` are not emulated.
- `INT 21h` services 01h, 02h, 06h, 07h, 08h, 09h, 0Ah and 4Ch, `INT 20h`, and `INT 10h` service 0Eh.
- One segment. CS, DS, SS and ES all hold 0700h and cannot be changed to anything else, so video memory at B800h is not available.
- No preprocessor (`%include`, `%macro`, `%define`), `incbin` or `[map]`, because NASM could use them to read or write files on the server. Use `equ` for constants.
- MASM/emu8086 syntax such as `.model small` or `offset msg` does not assemble; the error comes with a hint.

A computed size such as `times 60000*60000 db 0` is not caught before NASM runs, so it can use a lot of memory until the 10-second limit. Do not expose this service to untrusted networks.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | `{"status": "ok", "service": "pegasus-compiler"}` |
| `POST /api/compile` | `{source, filename, language?}` to assembly, diagnostics and base64 binary |
| `POST /api/run` | `{source, filename, stdin, language?, trace?}` to output, assembly, diagnostics, exit code and trace |
| `POST /api/ai/explain-error` | `{source, assembly, diagnostic}` to `{answer, suggested_fix, diagnostic_code}` |
| `POST /api/ai/explain-assembly` | `{source, assembly}` to `{answer, lines}` |
| `POST /api/ai/chat` | `{prompt, source, assembly, diagnostics, history?}` to `{answer}` |
| `POST /api/ai/suggest` | `{source_before_cursor, source_after_cursor, line, column}` to `{suggestion, display_text, insert_text}` |

`language` is `c` or `asm`; without it, the file extension decides. The AI endpoints accept it too (default `c`).

With `"trace": true`, `trace` holds `names` (register order), `flag_bits`, `total_steps` and `steps`. Each step has the `registers` right after one instruction, its `line` in the source and its `assembly_line`. Step 0 is the initial state. Runs longer than 1,000 instructions keep the first 1,000 and the final state.

Compiler and runtime errors return HTTP 200 with entries in `diagnostics`. Invalid requests return 400, unexpected failures 500, and AI endpoints 503 when Groq is not configured or not reachable. Those bodies have a readable `detail`.

`stage` is `assembled` or `executed` on success. On failure it names the stage that stopped: `lexer`, `parser`, `semantic`, `assembler` or `execution`.

### Diagnostic codes

| Code | Meaning |
| --- | --- |
| `LEX001`-`LEX006` | Bad character, unterminated string or comment, bad number, preprocessor directive, bad escape |
| `PAR001`-`PAR003` | Missing `;`, `)`, `}` |
| `PAR004`-`PAR007` | Unexpected token, invalid expression, unsupported feature, too deeply nested |
| `SEM001`-`SEM007` | Undeclared variable, division by zero, duplicate declaration, empty format, bad format, argument count, literal wraps (warning) |
| `ASM001`-`ASM004` | NASM missing, NASM error, NASM timeout, program too large |
| `ASM005`-`ASM008` | Forbidden directive, `org 100h` missing (warning), no instructions, MASM syntax hint |
| `RUN001`-`RUN008` | Division by zero, division overflow, input ran out, instruction limit, time limit, output limit, unsupported instruction or service, execution left the program |

## Execution limits

5,000,000 instructions, 5 seconds, 64 KB of output, 64 KB of memory, 20,000 characters of source, 10 seconds for NASM. Programs have no access to files, processes or the network.
