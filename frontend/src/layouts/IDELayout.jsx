import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import ActivityBar from '../components/ActivityBar'
import AIAssistant from '../components/AIAssistant'
import CodeEditor from '../components/CodeEditor'
import EditorTabs from '../components/EditorTabs'
import EditorToolbar from '../components/EditorToolbar'
import Explorer from '../components/Explorer'
import ResizeHandle from '../components/ResizeHandle'
import {
  ConfirmationDialog,
  DeleteConfirmation,
  FileOperationDialog,
  InformationDialog,
  PreferencesDialog,
  QuickOpenDialog,
  UnsavedChangesDialog,
} from '../components/IDEOverlays'
import Navbar from '../components/Navbar'
import StatusBar from '../components/StatusBar'
import BottomPanel from '../panels/BottomPanel'
import BreakpointsPanel from '../panels/BreakpointsPanel'
import DebugConsole from '../panels/DebugConsole'
import VariablesPanel from '../panels/VariablesPanel'
import useBackendStatus from '../hooks/useBackendStatus'
import useEditorSettings from '../hooks/useEditorSettings'
import useEditorTabs from '../hooks/useEditorTabs'
import useFileSystem from '../hooks/useFileSystem'
import useKeyboardShortcuts from '../hooks/useKeyboardShortcuts'
import { findNode, findParent, flattenFiles, getDefaultFileContent } from '../utils/fileHelpers'
import { detectLanguage } from '../utils/languageDetector'
import { compileSource, runSource } from '../api/compilerApi'
import { createInitialProject } from '../data/initialProject'
import { createTerminalEntry, formatTerminalEntries } from '../utils/terminalHelpers'

const RUNNABLE_LANGUAGES = ['c', 'asm']
// Programs that read input: scanf in C, or INT 21h services 01h, 06h, 07h, 08h and 0Ah in assembly.
const READS_INPUT = {
  c: /\bscanf\s*\(/,
  asm: /^[^;]*\bmov\s+a(?:h\s*,\s*(?:0x)?0*[1678a]h?|x\s*,\s*(?:0x)?0*[1678a][\da-f]{2}h?)\s*(?:;|$)/im,
}

function getConnection(executionStatus, connected) {
  if (executionStatus === 'Compiling') return { state: 'busy', label: 'COMPILING' }
  if (executionStatus === 'Running') return { state: 'busy', label: 'RUNNING' }
  if (connected === null) return { state: 'busy', label: 'CONNECTING' }
  return connected
    ? { state: 'online', label: 'BACKEND CONNECTED' }
    : { state: 'offline', label: 'BACKEND UNAVAILABLE' }
}

export default function IDELayout() {
  const fileSystem = useFileSystem()
  const initialFileId = flattenFiles(fileSystem.tree)[0]?.id ?? null
  const tabs = useEditorTabs(initialFileId)
  const [settings, setSettings] = useEditorSettings()
  const [languageOverrides, setLanguageOverrides] = useState({})
  const [activeActivity, setActiveActivity] = useState('Editor')
  const [bottomTab, setBottomTab] = useState('OUTPUT')
  const [outputEntries, setOutputEntries] = useState([])
  const [executionStatus, setExecutionStatus] = useState('Ready')
  const [diagnostics, setDiagnostics] = useState([])
  // Result of the latest compilation: { fileId, language, source, assembly, diagnostics, trace }
  const [compilation, setCompilation] = useState(null)
  const [traceIndex, setTraceIndex] = useState(0)
  const [stdin, setStdin] = useState('')
  const backend = useBackendStatus()
  const [selectedDiagnosticId, setSelectedDiagnosticId] = useState(null)
  const [breakpoints, setBreakpoints] = useState(() => (
    findNode(fileSystem.tree, 'file-main-c')
      ? [{ id: 'file-main-c:15', fileId: 'file-main-c', line: 15, enabled: true }]
      : []
  ))
  const [debugStatus, setDebugStatus] = useState('Idle')
  const [debugMessages, setDebugMessages] = useState([])
  const [debugStep, setDebugStep] = useState(0)
  const [cursor, setCursor] = useState({ line: 1, column: 1 })
  const [explorerVisible, setExplorerVisible] = useState(true)
  const [aiVisible, setAiVisible] = useState(true)
  const [bottomVisible, setBottomVisible] = useState(true)
  const [debugPanels, setDebugPanels] = useState({ console: true, variables: true, breakpoints: true })
  const [focusMode, setFocusMode] = useState(false)
  const [explorerWidth, setExplorerWidth] = useState(null)
  const [assistantWidth, setAssistantWidth] = useState(null)
  const [bottomHeight, setBottomHeight] = useState(null)
  const [dialog, setDialog] = useState(null)
  const [selectedFolderId, setSelectedFolderId] = useState(() => (
    findParent(fileSystem.tree, initialFileId)?.id ?? fileSystem.tree.id
  ))
  const [notice, setNotice] = useState('')
  const editorRef = useRef(null)
  const workspaceRef = useRef(null)
  const pendingNavigation = useRef(null)
  const savedContents = useRef(null)
  const runIdRef = useRef(0)
  const isRunningRef = useRef(false)

  if (!savedContents.current) {
    savedContents.current = Object.fromEntries(flattenFiles(fileSystem.tree).map((file) => [file.id, file.content]))
  }

  const activeFile = tabs.activeFileId ? findNode(fileSystem.tree, tabs.activeFileId) : null
  const activeLanguage = activeFile ? languageOverrides[activeFile.id] || detectLanguage(activeFile.name) : 'plaintext'
  const fileTabs = useMemo(() => tabs.tabs
    .map((tab) => ({ ...tab, node: findNode(fileSystem.tree, tab.fileId) }))
    .filter((tab) => tab.node?.type === 'file'), [tabs.tabs, fileSystem.tree])
  const allFiles = useMemo(() => flattenFiles(fileSystem.tree), [fileSystem.tree])
  const activeBreakpoints = useMemo(
    () => breakpoints.filter((breakpoint) => breakpoint.fileId === activeFile?.id),
    [activeFile?.id, breakpoints],
  )
  const selectedDiagnostic = diagnostics.find((diagnostic) => diagnostic.id === selectedDiagnosticId) ?? null

  // Follow the selected register step in the editor while the file still matches the run.
  const executedLine = bottomVisible && bottomTab === 'REGISTERS' && compilation?.fileId === activeFile?.id
    && compilation?.source === activeFile?.content
    ? compilation?.trace?.steps[traceIndex]?.line ?? null
    : null

  const resizeExplorer = useCallback((delta) => {
    const workspace = workspaceRef.current
    const panel = workspace?.querySelector('.explorer')
    const center = workspace?.querySelector('.center-workspace')
    if (!panel || !center) return
    const current = explorerWidth ?? panel.getBoundingClientRect().width
    const centerWidth = center.getBoundingClientRect().width
    const max = Math.max(160, current + centerWidth - 340)
    setExplorerWidth(Math.min(max, Math.max(160, current + delta)))
  }, [explorerWidth])

  const resizeAssistant = useCallback((delta) => {
    const workspace = workspaceRef.current
    const panel = workspace?.querySelector('.ai-panel')
    const center = workspace?.querySelector('.center-workspace')
    if (!panel || !center) return
    const current = assistantWidth ?? panel.getBoundingClientRect().width
    const centerWidth = center.getBoundingClientRect().width
    const max = Math.max(200, current + centerWidth - 340)
    setAssistantWidth(Math.min(max, Math.max(200, current - delta)))
  }, [assistantWidth])

  const resizeBottom = useCallback((delta) => {
    const center = workspaceRef.current?.querySelector('.center-workspace')
    const panel = center?.querySelector('.lower-workspace')
    if (!panel || !center) return
    const current = bottomHeight ?? panel.getBoundingClientRect().height
    const centerHeight = center.getBoundingClientRect().height
    const max = Math.max(125, Math.min(centerHeight * 0.65, centerHeight - 250))
    setBottomHeight(Math.min(max, Math.max(125, current - delta)))
  }, [bottomHeight])

  useEffect(() => {
    const invalidTabs = tabs.tabs.filter((tab) => !findNode(fileSystem.tree, tab.fileId))
    if (invalidTabs.length) tabs.removeFiles(invalidTabs.map((tab) => tab.fileId))
  }, [fileSystem.tree, tabs.tabs, tabs.removeFiles])

  useEffect(() => {
    if (fileSystem.persistenceError) setNotice(fileSystem.persistenceError)
  }, [fileSystem.persistenceError])

  useEffect(() => {
    if (debugStatus !== 'Starting') return undefined
    const timer = window.setTimeout(() => {
      setDebugStatus('Running')
      setDebugMessages((current) => [
        ...current,
        createTerminalEntry('system', 'Simulated debug session is running. Sample values only.'),
      ])
    }, 300)
    return () => window.clearTimeout(timer)
  }, [debugStatus])

  useEffect(() => {
    if (debugStatus !== 'Running') return undefined
    const stepTimer = window.setInterval(() => {
      setDebugStep((current) => Math.min(5, current + 1))
    }, 1800)
    const completionTimer = window.setTimeout(() => {
      setDebugStep(5)
      setDebugStatus('Completed')
      setDebugMessages((current) => [
        ...current,
        createTerminalEntry('success', 'Simulated debug session completed. No program was executed.'),
      ])
    }, 10000)
    return () => {
      window.clearInterval(stepTimer)
      window.clearTimeout(completionTimer)
    }
  }, [debugStatus])

  useEffect(() => {
    const hasUnsavedChanges = fileTabs.some((tab) => tab.isDirty)
    if (!hasUnsavedChanges) return undefined
    const warnBeforeUnload = (event) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warnBeforeUnload)
    return () => window.removeEventListener('beforeunload', warnBeforeUnload)
  }, [fileTabs])

  const openFile = useCallback((fileId) => {
    const file = findNode(fileSystem.tree, fileId)
    if (!file || file.type !== 'file') return
    tabs.open(fileId)
    const parent = findParent(fileSystem.tree, fileId)
    if (parent) setSelectedFolderId(parent.id)
  }, [fileSystem.tree, tabs.open])

  const moveEditorToLocation = useCallback((editor, line, column) => {
    const model = editor.getModel()
    const lineNumber = Math.max(1, Math.min(line, model?.getLineCount() ?? line))
    const columnNumber = Math.max(1, Math.min(column, model?.getLineMaxColumn(lineNumber) ?? column))
    editor.setPosition({ lineNumber, column: columnNumber })
    editor.revealLineInCenter(lineNumber)
    editor.focus()
    setCursor({ line: lineNumber, column: columnNumber })
  }, [])

  const navigateToLocation = useCallback((fileId, line, column = 1) => {
    const file = findNode(fileSystem.tree, fileId)
    if (!file || file.type !== 'file') {
      setNotice('The source file for this location is no longer available')
      return
    }
    pendingNavigation.current = { fileId, line, column }
    if (tabs.activeFileId === fileId && editorRef.current) {
      moveEditorToLocation(editorRef.current, line, column)
      pendingNavigation.current = null
    } else {
      openFile(fileId)
    }
  }, [fileSystem.tree, moveEditorToLocation, openFile, tabs.activeFileId])

  const handleEditorReady = useCallback((editor) => {
    editorRef.current = editor
    const target = pendingNavigation.current
    if (editor && target?.fileId === activeFile?.id) {
      moveEditorToLocation(editor, target.line, target.column)
      pendingNavigation.current = null
    }
  }, [activeFile?.id, moveEditorToLocation])

  const getAssistantEditorContext = useCallback(() => {
    if (!activeFile) return null
    const editor = editorRef.current
    const model = editor?.getModel()
    const selection = editor?.getSelection()
    const selectedCode = selection && !selection.isEmpty() && model
      ? model.getValueInRange(selection)
      : ''
    const range = selection && !selection.isEmpty()
      ? {
        startLineNumber: selection.startLineNumber,
        startColumn: selection.startColumn,
        endLineNumber: selection.endLineNumber,
        endColumn: selection.endColumn,
      }
      : null
    return {
      fileId: activeFile.id,
      fileName: activeFile.name,
      language: activeLanguage,
      code: selectedCode || model?.getValue() || activeFile.content,
      source: model?.getValue() ?? activeFile.content,
      selectedCode,
      range,
      modelVersion: model?.getVersionId() ?? null,
    }
  }, [activeFile, activeLanguage])

  const insertAssistantCode = useCallback((code, context, replaceSelection) => {
    const editor = editorRef.current
    const model = editor?.getModel()
    if (!editor || !model || !activeFile) {
      setNotice('Open a file in the editor before inserting code')
      return
    }
    if (context?.fileId && context.fileId !== activeFile.id) {
      setNotice(`Open ${context.fileName} to insert code from that response`)
      return
    }

    let range
    let insertedText = code
    if (replaceSelection) {
      if (!context?.range || !context.selectedCode) {
        setNotice('No captured code selection is available to replace')
        return
      }
      if (model.getVersionId() !== context.modelVersion || model.getValueInRange(context.range) !== context.selectedCode) {
        setNotice('The selected code has changed; request a new response before replacing it')
        return
      }
      range = context.range
    } else {
      const position = editor.getPosition() ?? { lineNumber: 1, column: 1 }
      const lineContent = model.getLineContent(position.lineNumber)
      range = {
        startLineNumber: position.lineNumber,
        startColumn: position.column,
        endLineNumber: position.lineNumber,
        endColumn: position.column,
      }
      if (lineContent.length) {
        if (position.column === 1) {
          insertedText = code.endsWith('\n') ? code : `${code}\n`
        } else if (position.column === lineContent.length + 1) {
          insertedText = `\n${code}`
        } else {
          insertedText = `\n${code}\n`
        }
      }
    }

    try {
      editor.executeEdits('pegasus-ai-assistant', [{ range, text: insertedText, forceMoveMarkers: true }])
      editor.focus()
      setNotice(replaceSelection ? 'Generated code replaced the captured selection' : 'Generated code inserted at the editor cursor')
    } catch (error) {
      console.error('Could not insert assistant code into Monaco.', error)
      setNotice('Could not insert code into the editor')
    }
  }, [activeFile])

  const toggleBreakpoint = useCallback((fileId, line) => {
    const id = `${fileId}:${line}`
    setBreakpoints((current) => {
      const existing = current.find((breakpoint) => breakpoint.id === id)
      return existing
        ? current.filter((breakpoint) => breakpoint.id !== id)
        : [...current, { id, fileId, line, enabled: true }]
    })
  }, [])

  const addBreakpointAtCursor = useCallback(() => {
    if (!activeFile) return
    const id = `${activeFile.id}:${cursor.line}`
    setBreakpoints((current) => current.some((breakpoint) => breakpoint.id === id)
      ? current
      : [...current, { id, fileId: activeFile.id, line: cursor.line, enabled: true }])
    setNotice(`Breakpoint added at ${activeFile.name}:${cursor.line}`)
  }, [activeFile, cursor.line])

  const appendDebugMessage = useCallback((type, text) => {
    setDebugMessages((current) => [...current, createTerminalEntry(type, text)])
  }, [])

  const startDebug = useCallback(() => {
    if (!activeFile) {
      setDebugStatus('Stopped')
      appendDebugMessage('error', 'Cannot start a simulated debug session without an open file.')
      return
    }
    setDebugStep(0)
    setDebugStatus('Starting')
    appendDebugMessage('system', `Starting simulated debug session for ${activeFile.name}…`)
  }, [activeFile, appendDebugMessage])

  const pauseDebug = useCallback(() => {
    if (debugStatus !== 'Running') return
    setDebugStatus('Paused')
    appendDebugMessage('system', 'Simulated debug session paused.')
  }, [appendDebugMessage, debugStatus])

  const resumeDebug = useCallback(() => {
    if (debugStatus !== 'Paused') return
    setDebugStatus('Running')
    appendDebugMessage('system', 'Simulated debug session resumed.')
  }, [appendDebugMessage, debugStatus])

  const stopDebug = useCallback(() => {
    if (['Idle', 'Stopped', 'Completed'].includes(debugStatus)) return
    setDebugStatus('Stopped')
    appendDebugMessage('system', 'Simulated debug session stopped.')
  }, [appendDebugMessage, debugStatus])

  const restartDebug = useCallback(() => {
    if (!activeFile) {
      setDebugStatus('Stopped')
      appendDebugMessage('error', 'Cannot restart a simulated debug session without an open file.')
      return
    }
    setDebugStep(0)
    setDebugStatus('Starting')
    appendDebugMessage('system', `Restarting simulated debug session for ${activeFile.name}…`)
  }, [activeFile, appendDebugMessage])

  const createFile = useCallback((parentId, type, name) => {
    const node = fileSystem.create(parentId, type, name, type === 'file' ? getDefaultFileContent(name) : '')
    if (type === 'file') {
      setSelectedFolderId(parentId)
      savedContents.current[node.id] = node.content
      tabs.open(node.id)
      setNotice(`${node.name} created`)
    } else {
      setSelectedFolderId(node.id)
      setNotice(`${node.name} folder created`)
    }
    return node
  }, [fileSystem.create, tabs.open])

  const requestCreateFile = useCallback(() => {
    setDialog({ type: 'create', mode: 'file', parentId: selectedFolderId || fileSystem.tree.id })
  }, [selectedFolderId, fileSystem.tree.id])

  const requestCreateFolder = useCallback(() => {
    setDialog({ type: 'create', mode: 'folder', parentId: selectedFolderId || fileSystem.tree.id })
  }, [selectedFolderId, fileSystem.tree.id])

  const saveFile = useCallback((fileId = tabs.activeFileId) => {
    if (!fileId) return
    const file = findNode(fileSystem.tree, fileId)
    if (!file || file.type !== 'file') return
    savedContents.current[fileId] = file.content
    tabs.setDirty(fileId, false)
    setNotice(`${file.name} saved`)
  }, [fileSystem.tree, tabs.activeFileId, tabs.setDirty])

  const requestCloseTab = useCallback((fileId = tabs.activeFileId) => {
    if (!fileId) return
    const tab = tabs.tabs.find((item) => item.fileId === fileId)
    if (tab?.isDirty) {
      setDialog({ type: 'close-confirm', fileId })
      return
    }
    tabs.close(fileId)
  }, [tabs.activeFileId, tabs.tabs, tabs.close])

  const closeDirtyTab = () => {
    if (dialog?.fileId) {
      fileSystem.updateContent(dialog.fileId, savedContents.current[dialog.fileId] ?? '')
      tabs.close(dialog.fileId)
    }
    setDialog(null)
  }

  const saveAndCloseTab = () => {
    if (dialog?.fileId) saveFile(dialog.fileId)
    if (dialog?.fileId) tabs.close(dialog.fileId)
    setDialog(null)
  }

  const removeNode = useCallback((nodeId) => {
    const node = findNode(fileSystem.tree, nodeId)
    if (!node || node.id === fileSystem.tree.id) return
    const removedFileIds = flattenFiles(node).map((file) => file.id)
    const parent = findParent(fileSystem.tree, nodeId)
    fileSystem.remove(nodeId)
    tabs.removeFiles(removedFileIds)
    removedFileIds.forEach((id) => { delete savedContents.current[id] })
    setBreakpoints((current) => current.filter((breakpoint) => !removedFileIds.includes(breakpoint.fileId)))
    setDiagnostics((current) => current.filter((diagnostic) => !removedFileIds.includes(diagnostic.fileId)))
    setSelectedDiagnosticId((current) => (
      diagnostics.some((diagnostic) => diagnostic.id === current && removedFileIds.includes(diagnostic.fileId)) ? null : current
    ))
    setLanguageOverrides((current) => {
      const next = { ...current }
      removedFileIds.forEach((id) => { delete next[id] })
      return next
    })
    if (selectedFolderId === nodeId || (node.type === 'folder' && findNode(node, selectedFolderId))) {
      setSelectedFolderId(parent?.id ?? fileSystem.tree.id)
    }
    setNotice(`${node.name} deleted`)
  }, [diagnostics, fileSystem.tree, fileSystem.remove, fileSystem.tree.id, selectedFolderId, tabs.removeFiles])

  const handleEditorChange = (value) => {
    if (!activeFile) return
    fileSystem.updateContent(activeFile.id, value)
    tabs.setDirty(activeFile.id, value !== savedContents.current[activeFile.id])
  }

  const compileAndRun = useCallback(async () => {
    if (isRunningRef.current) return
    const print = (...entries) => setOutputEntries((current) => [
      ...current,
      ...entries.map(([type, text]) => createTerminalEntry(type, text)),
    ])
    const fail = (message) => {
      setExecutionStatus('Failed')
      setBottomTab('OUTPUT')
      print(['error', message])
    }

    setBottomVisible(true)
    if (!activeFile || !RUNNABLE_LANGUAGES.includes(activeLanguage)) {
      fail(activeFile ? `${activeFile.name} is not a C or assembly file. Open a .c or .asm file to run it.` : 'Open a C or .asm file first.')
      return
    }

    const { id: fileId, name, content: source } = activeFile
    const language = activeLanguage
    const isAssembly = language === 'asm'
    if (!source.trim()) {
      fail(`${name} is empty.`)
      return
    }
    const runId = ++runIdRef.current
    const isCurrent = () => runIdRef.current === runId // false once the project was reset
    const showDiagnostics = (items) => setDiagnostics(items.map((item, index) => ({ ...item, id: `run-${runId}-${index}`, fileId })))

    isRunningRef.current = true
    setSelectedDiagnosticId(null)
    setExecutionStatus('Compiling')
    print(['system', `${isAssembly ? 'Assembling' : 'Compiling'} ${name}…`])
    try {
      const compiled = await compileSource(source, name, language)
      if (!isCurrent()) return
      setCompilation({ fileId, language, source, assembly: compiled.assembly, diagnostics: compiled.diagnostics, trace: null })
      showDiagnostics(compiled.diagnostics)
      if (!compiled.success) {
        const errorCount = compiled.diagnostics.filter((item) => item.severity === 'error').length
        setExecutionStatus('Failed')
        setBottomTab('ERRORS')
        print(['error', `${isAssembly ? 'Assembly' : 'Compilation'} failed with ${errorCount} error${errorCount === 1 ? '' : 's'}. See the ERRORS tab.`])
        return
      }

      setExecutionStatus('Running')
      // Stay on the register table when re-running from it.
      setBottomTab((current) => (current === 'REGISTERS' ? current : 'OUTPUT'))
      const result = await runSource(source, name, stdin, { language, trace: true })
      if (!isCurrent()) return
      setCompilation({ fileId, language, source, assembly: result.assembly, diagnostics: result.diagnostics, trace: result.trace })
      setTraceIndex(Math.max(0, (result.trace?.steps.length ?? 0) - 1))
      showDiagnostics(result.diagnostics)
      if (result.output) print(['stdout', result.output])
      if (result.success) {
        setExecutionStatus('Completed')
        print(['success', `Program finished with exit code ${result.exit_code} in ${result.duration_ms} ms.`])
      } else {
        setExecutionStatus('Failed')
        setBottomTab('OUTPUT')
        print(...result.diagnostics
          .filter((item) => item.severity === 'error')
          .map((item) => ['error', `Runtime error at line ${item.line}: ${item.message}`]))
        if (result.diagnostics.some((item) => item.code === 'RUN003')) {
          print(['system', 'Type the values the program reads in the INPUT field below, then run again.'])
        }
      }
    } catch (error) {
      if (isCurrent()) fail(error.message)
      backend.refresh()
    } finally {
      isRunningRef.current = false
    }
  }, [activeFile, activeLanguage, backend.refresh, stdin])

  const copyOutput = async () => {
    if (!outputEntries.length) {
      setNotice('There is no terminal output to copy')
      return
    }
    try {
      await navigator.clipboard.writeText(formatTerminalEntries(outputEntries))
      setNotice('Terminal output copied')
    } catch (error) {
      console.error('Could not copy the terminal output.', error)
      setNotice('Clipboard access failed. Allow clipboard access and try again.')
    }
  }

  const selectDiagnostic = (diagnostic) => {
    setSelectedDiagnosticId(diagnostic.id)
    navigateToLocation(diagnostic.fileId, diagnostic.line, diagnostic.column)
  }

  const toggleDebugPanels = () => {
    const areAllVisible = Object.values(debugPanels).every(Boolean)
    setDebugPanels({ console: !areAllVisible, variables: !areAllVisible, breakpoints: !areAllVisible })
  }

  const handleAction = (action) => {
    switch (action) {
      case 'new-file': requestCreateFile(); break
      case 'new-folder': requestCreateFolder(); break
      case 'close-file': requestCloseTab(); break
      case 'save-file': saveFile(); break
      case 'undo': editorRef.current?.trigger('menu', 'undo', null); break
      case 'redo': editorRef.current?.trigger('menu', 'redo', null); break
      case 'select-all':
        editorRef.current?.focus()
        editorRef.current?.trigger('menu', 'editor.action.selectAll', null)
        break
      case 'toggle-explorer': setExplorerVisible((visible) => !visible); break
      case 'toggle-ai': setAiVisible((visible) => !visible); break
      case 'toggle-bottom': setBottomVisible((visible) => !visible); break
      case 'run': compileAndRun(); break
      case 'toggle-debug': toggleDebugPanels(); break
      case 'find': editorRef.current?.getAction('actions.find')?.run(); break
      case 'replace': editorRef.current?.getAction('editor.action.startFindReplaceAction')?.run(); break
      case 'toggle-wrap': setSettings((current) => ({ ...current, wordWrap: current.wordWrap === 'on' ? 'off' : 'on' })); break
      case 'settings': setDialog({ type: 'settings' }); break
      case 'quick-open': setDialog({ type: 'quick-open' }); break
      case 'clear-chat': window.dispatchEvent(new CustomEvent('pegasus:clear-chat')); break
      case 'reset-project': setDialog({ type: 'reset-confirm' }); break
      case 'toggle-focus': setFocusMode((enabled) => !enabled); break
      case 'language-c': if (activeFile) setLanguageOverrides((current) => ({ ...current, [activeFile.id]: 'c' })); break
      case 'about': setDialog({ type: 'about' }); break
      default: break
    }
  }

  const handleActivity = (name) => {
    setFocusMode(false)
    setActiveActivity(name)
    if (name === 'Explorer') setExplorerVisible((visible) => activeActivity === 'Explorer' ? !visible : true)
    else if (name === 'Run') compileAndRun()
    else if (name === 'Debug') setDebugPanels({ console: true, variables: true, breakpoints: true })
    else if (name === 'AI Assistant') setAiVisible((visible) => activeActivity === 'AI Assistant' ? !visible : true)
    else if (name === 'Settings') setDialog({ type: 'settings' })
    else if (name === 'About') setDialog({ type: 'about' })
  }

  const resetProject = () => {
    const replacement = createInitialProject()
    const initialId = flattenFiles(replacement)[0]?.id
    fileSystem.reset()
    tabs.removeFiles(tabs.tabs.map((tab) => tab.fileId))
    if (initialId) tabs.open(initialId)
    savedContents.current = Object.fromEntries(flattenFiles(replacement).map((file) => [file.id, file.content]))
    setOutputEntries([])
    setExecutionStatus('Ready')
    runIdRef.current += 1
    setDiagnostics([])
    setCompilation(null)
    setStdin('')
    setSelectedDiagnosticId(null)
    setBreakpoints([{ id: 'file-main-c:15', fileId: 'file-main-c', line: 15, enabled: true }])
    setDebugStatus('Idle')
    setDebugMessages([])
    setDebugStep(0)
    setSettings({ fontSize: 14, tabSize: 4, wordWrap: 'off', minimapEnabled: true, lineNumbers: true })
    setCursor({ line: 1, column: 1 })
    editorRef.current?.setPosition({ lineNumber: 1, column: 1 })
    setSelectedFolderId(findParent(replacement, initialId)?.id ?? replacement.id)
    setLanguageOverrides({})
    setDialog(null)
    setNotice('Project reset')
  }

  useKeyboardShortcuts({
    editorRef,
    onSave: saveFile,
    onNewFile: requestCreateFile,
    onNewFolder: requestCreateFolder,
    onCloseTab: requestCloseTab,
    onQuickOpen: () => setDialog({ type: 'quick-open' }),
    onRun: compileAndRun,
  })

  const confirmDeleteFromExplorer = (nodeId) => {
    const node = findNode(fileSystem.tree, nodeId)
    setDialog({ type: 'delete-confirm', nodeId, name: node?.name || '', nodeType: node?.type, affectedCount: node?.type === 'folder' ? flattenFiles(node).length : 0 })
  }

  return (
    <div className={`ide-shell${focusMode ? ' focus-mode' : ''}`}>
      <Navbar onAction={handleAction} focusMode={focusMode} connection={getConnection(executionStatus, backend.connected)} />
      <div className="workspace" ref={workspaceRef}>
        <ActivityBar active={activeActivity} onChange={handleActivity} />
        {explorerVisible && (
          <>
            <Explorer
              tree={fileSystem.tree}
              tabs={fileTabs}
              activeFileId={tabs.activeFileId}
              selectedFolderId={selectedFolderId}
              onOpen={openFile}
              onSelectFolder={setSelectedFolderId}
              onCloseTab={requestCloseTab}
              onCreate={createFile}
              onRename={(nodeId, name) => { fileSystem.rename(nodeId, name); setNotice('Name updated') }}
              onDelete={confirmDeleteFromExplorer}
              onResetProject={() => setDialog({ type: 'reset-confirm' })}
              style={explorerWidth ? { width: explorerWidth, flexBasis: explorerWidth, minWidth: 160 } : undefined}
            />
            {!focusMode && (
              <ResizeHandle
                axis="x"
                label="Resize Explorer"
                value={explorerWidth ?? 222}
                min={160}
                max={Math.max(160, (explorerWidth ?? 222) + (workspaceRef.current?.querySelector('.center-workspace')?.clientWidth ?? 0) - 340)}
                onResize={resizeExplorer}
              />
            )}
          </>
        )}
        <main className="center-workspace">
          <section className="editor-area panel">
            <EditorTabs
              tabs={fileTabs}
              activeFileId={tabs.activeFileId}
              onSelect={tabs.activate}
              onClose={requestCloseTab}
              onNewTab={requestCreateFile}
            />
            <EditorToolbar
              onFind={() => handleAction('find')}
              onReplace={() => handleAction('replace')}
              onSave={() => saveFile()}
              onNewFile={requestCreateFile}
              onSettings={() => setDialog({ type: 'settings' })}
              onToggleWrap={() => handleAction('toggle-wrap')}
              wordWrap={settings.wordWrap}
            />
            <div className="editor-stage">
              <div className="watermark" aria-hidden="true"><img src="/assets/pegasus-mark.svg" alt="" /></div>
              {activeFile ? (
                <CodeEditor
                  key={activeFile.id}
                  value={activeFile.content}
                  onChange={handleEditorChange}
                  language={activeLanguage}
                  onCursor={setCursor}
                  onEditorReady={handleEditorReady}
                  onToggleBreakpoint={(line) => toggleBreakpoint(activeFile.id, line)}
                  breakpoints={activeBreakpoints}
                  selectedDiagnostic={selectedDiagnostic}
                  executedLine={executedLine}
                  fileId={activeFile.id}
                  settings={settings}
                />
              ) : (
                <div className="no-open-file">
                  <img src="/assets/pegasus-mark.svg" alt="" />
                  <p>No file is open</p>
                  <button type="button" className="primary-action" onClick={requestCreateFile}>Create a file</button>
                </div>
              )}
              <div className="editor-state-indicator">{notice || 'Ready'}</div>
            </div>
            <div className="editor-footer">
              <span>Ln {cursor.line}, Col {cursor.column}</span>
              <span>Spaces: {settings.tabSize}</span>
              <span>UTF-8</span>
              <span>CRLF</span>
              <label className="language-select">
                <span className="sr-only">Editor language</span>
                <select
                  value={activeLanguage}
                  disabled={!activeFile}
                  onChange={(event) => activeFile && setLanguageOverrides((current) => ({ ...current, [activeFile.id]: event.target.value }))}
                >
                  <option value="c">C</option>
                  <option value="asm">8086 Assembly</option>
                  <option value="cpp">C++</option>
                  <option value="python">Python</option>
                  <option value="plaintext">Plain Text</option>
                </select>
              </label>
            </div>
          </section>
          {!focusMode && (
            <>
            <ResizeHandle
              axis="y"
              label="Resize bottom workspace"
              value={bottomHeight ?? 205}
              min={125}
              max={Math.max(125, (workspaceRef.current?.querySelector('.center-workspace')?.clientHeight ?? 0) * 0.65)}
              onResize={resizeBottom}
            />
            <div className={`lower-workspace${bottomVisible && bottomTab === 'REGISTERS' ? ' showing-registers' : ''}`} style={bottomHeight ? { height: bottomHeight, minHeight: 125 } : undefined}>
              <BottomPanel
                active={bottomTab}
                setActive={setBottomTab}
                outputEntries={outputEntries}
                executionStatus={executionStatus}
                diagnostics={diagnostics}
                files={allFiles}
                selectedDiagnosticId={selectedDiagnosticId}
                onSelectDiagnostic={selectDiagnostic}
                onClearDiagnostics={() => { setDiagnostics([]); setSelectedDiagnosticId(null) }}
                onRun={compileAndRun}
                onClearOutput={() => { setOutputEntries([]); setExecutionStatus('Ready') }}
                onCopyOutput={copyOutput}
                needsInput={READS_INPUT[activeLanguage]?.test(activeFile?.content ?? '') ?? false}
                stdin={stdin}
                onStdinChange={setStdin}
                assembly={compilation?.assembly ?? ''}
                trace={compilation?.trace ?? null}
                traceIndex={traceIndex}
                onTraceIndexChange={setTraceIndex}
                visible={bottomVisible}
                onClose={() => setBottomVisible(false)}
              />
              {debugPanels.console && (
                <DebugConsole
                  status={debugStatus}
                  messages={debugMessages}
                  onStart={startDebug}
                  onPause={pauseDebug}
                  onResume={resumeDebug}
                  onStop={stopDebug}
                  onRestart={restartDebug}
                  onClear={() => setDebugMessages([])}
                  onClose={() => setDebugPanels((panels) => ({ ...panels, console: false }))}
                />
              )}
              {debugPanels.variables && (
                <VariablesPanel
                  status={debugStatus}
                  debugStep={debugStep}
                  onClose={() => setDebugPanels((panels) => ({ ...panels, variables: false }))}
                />
              )}
              {debugPanels.breakpoints && (
                <BreakpointsPanel
                  breakpoints={breakpoints}
                  files={allFiles}
                  activeFileId={activeFile?.id}
                  onAdd={addBreakpointAtCursor}
                  onToggle={(id) => setBreakpoints((current) => current.map((item) => item.id === id ? { ...item, enabled: !item.enabled } : item))}
                  onRemove={(id) => setBreakpoints((current) => current.filter((item) => item.id !== id))}
                  onClear={() => setBreakpoints([])}
                  onNavigate={(breakpoint) => navigateToLocation(breakpoint.fileId, breakpoint.line)}
                  onClose={() => setDebugPanels((panels) => ({ ...panels, breakpoints: false }))}
                />
              )}
            </div>
            </>
          )}
        </main>
        <>
          {!focusMode && aiVisible && (
            <ResizeHandle
              axis="x"
              label="Resize AI Assistant"
              value={assistantWidth ?? 316}
              min={200}
              max={Math.max(200, (assistantWidth ?? 316) + (workspaceRef.current?.querySelector('.center-workspace')?.clientWidth ?? 0) - 340)}
              onResize={resizeAssistant}
            />
          )}
          <AIAssistant
            visible={aiVisible && !focusMode}
            onClose={() => setAiVisible(false)}
            style={assistantWidth ? { width: assistantWidth, flexBasis: assistantWidth, minWidth: 200 } : undefined}
            getEditorContext={getAssistantEditorContext}
            compilation={compilation}
            onInsertCode={insertAssistantCode}
            onNotice={setNotice}
          />
        </>
      </div>
      <StatusBar cursor={cursor} language={activeLanguage} tabSize={settings.tabSize} notice={fileSystem.persistenceError || notice} />
      {dialog?.type === 'create' && (
        <FileOperationDialog
          mode={dialog.mode}
          parentName={findNode(fileSystem.tree, dialog.parentId)?.path}
          onClose={() => setDialog(null)}
          onSubmit={(name) => createFile(dialog.parentId, dialog.mode, name)}
        />
      )}
      {dialog?.type === 'quick-open' && (
        <QuickOpenDialog files={allFiles} onClose={() => setDialog(null)} onSelect={(id) => { openFile(id); setDialog(null) }} />
      )}
      {dialog?.type === 'settings' && (
        <PreferencesDialog settings={settings} onChange={setSettings} onClose={() => setDialog(null)} onReset={() => setDialog({ type: 'reset-confirm' })} />
      )}
      {dialog?.type === 'delete-confirm' && (
        <DeleteConfirmation
          node={{ name: dialog.name, type: dialog.nodeType }}
          affectedCount={dialog.affectedCount}
          onClose={() => setDialog(null)}
          onConfirm={() => { removeNode(dialog.nodeId); setDialog(null) }}
        />
      )}
      {dialog?.type === 'close-confirm' && (
        <UnsavedChangesDialog
          fileName={findNode(fileSystem.tree, dialog.fileId)?.name}
          onCancel={() => setDialog(null)}
          onDiscard={closeDirtyTab}
          onSave={saveAndCloseTab}
        />
      )}
      {dialog?.type === 'reset-confirm' && (
        <ConfirmationDialog
          title="Reset project?"
          message="Replace the saved browser project and editor settings with the starter project?"
          confirmLabel="Reset project"
          onClose={() => setDialog(null)}
          onConfirm={resetProject}
        />
      )}
      {dialog?.type === 'about' && (
        <InformationDialog title="About PEGASUS IDE" onClose={() => setDialog(null)}>
          PEGASUS compiles a small C subset to 8086 assembly, or takes assembly you write in a .asm file, assembles it with NASM and runs it in an emulator. Files are kept in this browser. The debug panels are still a simulation.
        </InformationDialog>
      )}
    </div>
  )
}
