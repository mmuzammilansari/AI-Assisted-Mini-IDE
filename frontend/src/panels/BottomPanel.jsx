import { AlertCircle, Cpu, Table2, Terminal, X } from 'lucide-react'
import AssemblyPanel from './AssemblyPanel'
import ErrorPanel from './ErrorPanel'
import OutputPanel from './OutputPanel'
import RegistersPanel from './RegistersPanel'

const tabs = [
  { id: 'OUTPUT', icon: Terminal },
  { id: 'ERRORS', icon: AlertCircle },
  { id: 'ASSEMBLY OUTPUT', icon: Cpu },
  { id: 'REGISTERS', icon: Table2 },
]

export default function BottomPanel({
  active,
  setActive,
  outputEntries,
  executionStatus,
  diagnostics,
  files,
  selectedDiagnosticId,
  onSelectDiagnostic,
  onClearDiagnostics,
  onRun,
  onClearOutput,
  onCopyOutput,
  needsInput,
  stdin,
  onStdinChange,
  assembly,
  trace,
  traceIndex,
  onTraceIndexChange,
  visible,
  onClose,
}) {
  if (!visible) return null

  return (
    <section className="bottom-main panel" aria-label="Output workspace">
      <div className="bottom-tabs" role="tablist" aria-label="Output views">
        {tabs.map(({ id, icon: Icon }) => (
          <button
            type="button"
            key={id}
            role="tab"
            aria-selected={active === id}
            className={active === id ? 'active' : ''}
            onClick={() => setActive(id)}
          >
            <Icon size={14} aria-hidden="true" />{id}
          </button>
        ))}
        <div className="panel-spacer" />
        <button type="button" className="plain-icon" onClick={onClose} title="Close output panel" aria-label="Close output panel"><X size={15} /></button>
      </div>
      <div className="bottom-content">
        {active === 'OUTPUT' && (
          <OutputPanel
            entries={outputEntries}
            status={executionStatus}
            onRun={onRun}
            onClear={onClearOutput}
            onCopy={onCopyOutput}
            needsInput={needsInput}
            stdin={stdin}
            onStdinChange={onStdinChange}
          />
        )}
        {active === 'ERRORS' && (
          <ErrorPanel
            diagnostics={diagnostics}
            files={files}
            selectedId={selectedDiagnosticId}
            onSelect={onSelectDiagnostic}
            onClear={onClearDiagnostics}
          />
        )}
        {active === 'ASSEMBLY OUTPUT' && <AssemblyPanel assembly={assembly} />}
        {active === 'REGISTERS' && <RegistersPanel trace={trace} assembly={assembly} index={traceIndex} onIndexChange={onTraceIndexChange} />}
      </div>
    </section>
  )
}
