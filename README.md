# PEGASUS — 8086 Assembly IDE

PEGASUS is a browser IDE for a COAL university project. It compiles a small C subset to 8086 assembly, or takes assembly you write in a `.asm` file, assembles it with NASM into a `.COM` binary, runs that in an 8086 emulator, and shows the output, registers, assembly and errors next to the Monaco editor. An optional assistant powered by Groq explains code, errors and assembly.

## Requirements

- Node.js 18.18+ (Node.js 20 LTS recommended) and npm 9+
- Python 3.11+
- [NASM](https://www.nasm.us) (`winget install NASM.NASM`, `apt install nasm` or `brew install nasm`)

## Install and run

Terminal 1, backend (macOS / Linux):

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1` instead of the `source` line.

Terminal 2, frontend:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173, enter this in `main.c`, and press **Ctrl+Enter** (Run > Compile and Run):

```c
int a = 10;
int b = 20;
printf("%d", a + b);
```

The Output tab shows `30`. For programs that use `scanf`, type the values in the INPUT field of the Output tab before running.

To write assembly, create a file ending in `.asm` (it starts with a working example), run it, and open the REGISTERS tab.

To enable the AI assistant, copy `backend/.env.example` to `backend/.env`, paste your key from https://console.groq.com/keys after `GROQ_API_KEY=`, and restart the backend. If the backend is not at `http://localhost:8000`, set `VITE_BACKEND_URL` for the frontend. If Vite reports a port other than 5173, set `PEGASUS_ALLOWED_ORIGINS` on the backend to that address.

The supported C subset and assembly, API, diagnostic codes and limits are described in [backend/README.md](backend/README.md).

## Build and preview

```bash
cd frontend
npm run build
npm run preview
```

## Phase 3 functionality

- Nested virtual project tree with stable unique IDs, paths, file types, and text content.
- Create files/folders in the selected directory; rename and delete items from the explorer right-click menu.
- Duplicate sibling names are rejected. Folder renames update descendant paths. Deleting a folder removes its open child tabs after confirmation.
- Monaco editor with automatic C, 8086 assembly, C++, Python, and plain-text language selection; editor language can also be changed manually.
- Multiple file tabs, active-file synchronization, unsaved indicators, save/discard confirmation on tab close, and quick file opening.
- Monaco find/replace UI, syntax highlighting, line numbers, folding, bracket matching/auto-closing, minimap, word wrap, indentation, smooth scrolling, and multiple cursors.
- Font size, tab size, line numbers, word wrap, and minimap settings.
- Project content/tree and editor preferences persist in browser `localStorage`. Changes are written to the virtual project as you edit and survive refresh; Ctrl+S clears the unsaved indicator.
- Reset the saved project from Explorer actions or Editor Settings.
- Existing PEGASUS branding, dark navy/cyan layout, AI assistant, and bottom workspace are preserved.

## Phase 4 output and debugging workspace

- Compile and Run sends the active C or assembly file to the backend. Output keeps a timestamped, session-only history that can be copied, cleared and scrolled. Its status is Ready, Compiling, Running, Completed or Failed.
- Assembly Output shows the NASM assembly generated from the file, with copy and `main.asm` download.
- Registers shows every register and flag after each instruction of the last run: hex and decimal values, the value before, and highlighted changes. Step or play through the run, or open History for a table of all steps. The editor highlights the line of the selected step. It works for C files too. While this tab is open it uses the full width, and the simulated debug panels are hidden.
- Errors lists compiler and runtime diagnostics with severity filters, source and code. Clicking one moves the editor to that line and column.
- The top bar shows whether the backend is connected.
- The Debug Console provides simulated Idle, Starting, Running, Paused, Stopped, and Completed states, plus start, pause, resume, stop, restart, and clear actions.
- Variables are illustrative local/global samples shown only during an active simulated debug session; their values advance as the simulated session progresses.
- Breakpoints can be toggled in the Monaco gutter, added at the current cursor, enabled/disabled, removed, cleared, and navigated to. Their state is shared with the panel across open files for the current page session.
- Output history, diagnostics, breakpoints, and debug state are temporary UI state and are not persisted after refresh. The existing virtual project and editor preferences remain persisted.

## Phase 5 AI assistant

- The assistant sends the active file, and the generated assembly and diagnostics when they match it, to Groq through the backend. The API key never reaches the browser.
- Send with Enter or insert a newline with Shift+Enter. Explain, Find errors, Optimize and Explain Assembly are one-click actions. Find errors compiles the file first, so it explains real diagnostics.
- While you pause typing in a C or assembly file, a suggestion may appear in the editor; press Tab to accept it. If AI is unavailable, suggestions switch off quietly.
- Messages show timestamps and captured file/selection context. Assistant responses support headings, lists, inline formatting, and code blocks with copy, insert-at-cursor, and explicit replace-selection actions. Replace is rejected if the captured selection has changed.
- Start chats, switch between recent conversations, clear the current chat, or delete a conversation. Clear and delete actions ask for confirmation. Conversation history is stored in browser `localStorage`; it may include the code context you asked the assistant to analyze. A browser-storage warning is shown if persistence fails.
- A response can be regenerated from its original prompt/context. Interrupted responses are marked after a refresh and can be regenerated. Clipboard errors and assistant/storage failures are surfaced in the panel.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| Ctrl+S | Save the active file |
| Ctrl+N | Create a file |
| Ctrl+Shift+N | Create a folder |
| Ctrl+O | Open the file picker |
| Ctrl+W | Close the active tab (asks before discarding unsaved changes) |
| Ctrl+Enter | Compile and run the active C or assembly file |
| Ctrl+F | Monaco find |
| Ctrl+H | Monaco find and replace |
| Ctrl+Z | Undo in Monaco |
| Ctrl+Shift+Z | Redo in Monaco |
| Ctrl+P | Quick open by file name or path |
| Escape | Close the active modal or open menu |

Monaco provides match navigation, current/all replacement, and search highlights in its built-in find widget. The browser's native Ctrl+Z / Ctrl+Shift+Z behavior is preserved while the editor has focus.
Ctrl+O and Ctrl+P both open the existing file picker. A command palette is not part of this frontend, so Ctrl+Shift+P is not assigned.

## Architecture

The compiler service is under `backend/` (see its README). The Vite application, package manifests, assets, and source code are under `frontend/`. The repository-level README and `.gitignore` remain at the root. Paths in the source tree below are relative to `frontend/`.

```text
src/
  api/
    compilerApi.js           Backend client
  components/
    Explorer.jsx             Recursive project tree and context menus
    IDEOverlays.jsx          File dialogs, confirmations, settings, quick open
    CodeEditor.jsx           Monaco theme, editor features, diagnostics, and breakpoint markers
    EditorTabs.jsx           Multi-file tabs and dirty indicators
    EditorToolbar.jsx        Save, search, wrap, and settings actions
    Navbar.jsx               Menus and Phase 2 shell controls
    ActivityBar.jsx
    AIAssistant.jsx          Chat state, actions, and response orchestration
    ChatHistory.jsx          Switch and delete persisted conversations
    ChatMessage.jsx          Timestamped user/assistant messages and context
    MarkdownContent.jsx      Safe lightweight Markdown and assistant code blocks
    ChatCodeBlock.jsx        Copy/insert/replace actions for generated snippets
    StatusBar.jsx
  hooks/
    useFileSystem.js         Project operations and localStorage persistence
    useEditorTabs.js         Active and open editor tabs
    useEditorSettings.js     Persisted Monaco preferences
    useKeyboardShortcuts.js  Application shortcuts and cleanup
    useBackendStatus.js      Backend connection polling
    useAIConversations.js    Persistent local conversation history
  utils/
    fileHelpers.js           Tree traversal, validation, and file operations
    asmLanguage.js           NASM highlighting for Monaco
    languageDetector.js      File extension to Monaco language
    assistantRequests.js     Turns assistant actions into backend requests
    inlineSuggestions.js     Monaco inline completion provider
    terminalHelpers.js       Timestamped terminal entries and clipboard formatting
  data/
    initialProject.js        Starter virtual project
    mockData.js              Sample editor files
  layouts/
    IDELayout.jsx            State orchestration and existing IDE layout
  panels/
    BottomPanel.jsx          Output, diagnostics, assembly, and registers tabs
    OutputPanel.jsx          Program output and scanf input
    ErrorPanel.jsx           Filterable compiler diagnostics
    AssemblyPanel.jsx        Generated 8086 assembly
    RegistersPanel.jsx       Register values and history of the last run
    DebugConsole.jsx         Simulated debugger controls and messages
    VariablesPanel.jsx       Sample variable inspector
    BreakpointsPanel.jsx     Synchronized local breakpoint list
```

The virtual file tree is the source of truth for edited text. `useFileSystem` persists that tree under `pegasus-ide-phase-3-project`; `useEditorSettings` stores preferences under `pegasus-ide-phase-3-editor-preferences`. Missing or invalid saved projects fall back to the starter project. If browser storage is unavailable or full, the status bar reports that changes may not persist.

## Scope and limitations

- Only the C subset and the assembly in [backend/README.md](backend/README.md) work; one file at a time, so the sample `utils.c`, which defines a function, reports errors.
- The debug console, variables and breakpoints are still simulated. The Registers tab replays a finished run; it cannot change values or pause a program.
- AI answers can be wrong. Diagnostics, assembly and output always come from the compiler.
- Project files and edits are virtual browser data; they do not read or write files on the host computer.
- `logo.png` is represented as a sample virtual file, not a generated binary image.

## Technology

React 18, Vite, Tailwind CSS v4 (Vite plugin), `@monaco-editor/react`, Monaco Editor, and Lucide React. The backend uses FastAPI, NASM, and the Groq Python SDK.
