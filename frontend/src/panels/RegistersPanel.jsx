import { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, Pause, Play } from 'lucide-react'

const PLAY_INTERVAL = 700
const GROUPS = [
  { title: 'General', names: ['AX', 'BX', 'CX', 'DX'] },
  { title: 'Pointer and index', names: ['SI', 'DI', 'BP', 'SP', 'IP'] },
  { title: 'Segment', names: ['CS', 'DS', 'SS', 'ES'] },
]

const hex = (value) => `${value.toString(16).toUpperCase().padStart(4, '0')}h`
const signed = (value) => (value > 0x7fff ? value - 0x10000 : value)
const instructionText = (line = '') => line.replace(/^((?:'[^']*'|"[^"]*"|`[^`]*`|[^;'"`])*);.*$/, '$1').trim()

function RegisterTable({ group, columns, current, previous }) {
  return (
    <table className="registers-table">
      <caption>{group.title}</caption>
      <thead><tr><th scope="col">Register</th><th scope="col">Hex</th><th scope="col">Decimal</th><th scope="col">Before</th></tr></thead>
      <tbody>
        {group.names.map((name) => {
          const value = current[columns[name]]
          const before = previous?.[columns[name]]
          const changed = previous !== undefined && before !== value
          return (
            <tr key={name} className={changed ? 'register-changed' : ''}>
              <th scope="row">{name}</th>
              <td>{hex(value)}</td>
              <td>{signed(value)}</td>
              <td className="register-before">{changed ? hex(before) : '–'}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function FlagList({ bits, current, previous }) {
  return (
    <div className="flag-list" aria-label="Flags">
      {Object.entries(bits).map(([name, bit]) => {
        const value = current >> bit & 1
        const changed = previous !== undefined && (previous >> bit & 1) !== value
        return <span key={name} className={`${value ? 'flag-set' : ''}${changed ? ' register-changed' : ''}`}>{name} <b>{value}</b></span>
      })}
    </div>
  )
}

export default function RegistersPanel({ trace, assembly, index, onIndexChange }) {
  const [view, setView] = useState('values')
  const [playing, setPlaying] = useState(false)
  const selectedRowRef = useRef(null)
  const lines = useMemo(() => assembly.split('\n'), [assembly])
  const steps = trace?.steps ?? []
  const last = steps.length - 1

  useEffect(() => setPlaying(false), [trace])

  useEffect(() => {
    if (!playing) return undefined
    if (index >= last) {
      setPlaying(false)
      return undefined
    }
    const timer = window.setTimeout(() => onIndexChange(index + 1), PLAY_INTERVAL)
    return () => window.clearTimeout(timer)
  }, [index, last, onIndexChange, playing])

  useEffect(() => {
    if (view === 'history') selectedRowRef.current?.scrollIntoView({ block: 'nearest' })
  }, [index, view])

  if (!steps.length) {
    return <div className="empty-panel"><span>No register values yet. Compile and run a C or .asm file to follow the registers step by step.</span></div>
  }

  const columns = Object.fromEntries(trace.names.map((name, column) => [name, column]))
  const step = steps[index]
  const current = step.registers
  const previous = steps[index - 1]?.registers
  const describe = (item) => (item.step === 0 ? 'Start of program' : instructionText(lines[item.assembly_line - 1]) || '…')
  const go = (target) => {
    setPlaying(false)
    onIndexChange(Math.min(last, Math.max(0, target)))
  }
  const togglePlay = () => {
    if (!playing && index >= last) onIndexChange(0)
    setPlaying(!playing)
  }

  return (
    <div className="registers-panel">
      <div className="registers-toolbar">
        <button type="button" className="assembly-action" onClick={() => go(0)} disabled={index === 0} title="First step" aria-label="First step"><ChevronsLeft size={13} /></button>
        <button type="button" className="assembly-action" onClick={() => go(index - 1)} disabled={index === 0} title="Previous step" aria-label="Previous step"><ChevronLeft size={13} /></button>
        <button type="button" className="assembly-action" onClick={togglePlay} title={playing ? 'Pause' : 'Play steps'} aria-label={playing ? 'Pause' : 'Play steps'}>{playing ? <Pause size={13} /> : <Play size={13} />}</button>
        <button type="button" className="assembly-action" onClick={() => go(index + 1)} disabled={index === last} title="Next step" aria-label="Next step"><ChevronRight size={13} /></button>
        <button type="button" className="assembly-action" onClick={() => go(last)} disabled={index === last} title="Last step" aria-label="Last step"><ChevronsRight size={13} /></button>
        <span className="registers-step">Step {step.step} / {trace.total_steps}</span>
        <code className="registers-instruction" title={describe(step)}>{step.line ? `Line ${step.line}: ` : ''}{describe(step)}</code>
        <span className="panel-spacer" />
        <div className="diagnostics-filters" role="group" aria-label="Register view">
          <button type="button" className={view === 'values' ? 'selected' : ''} aria-pressed={view === 'values'} onClick={() => setView('values')}>Values</button>
          <button type="button" className={view === 'history' ? 'selected' : ''} aria-pressed={view === 'history'} onClick={() => setView('history')}>History</button>
        </div>
      </div>
      <div className="registers-scroll">
        {view === 'values' ? (
          <>
            <FlagList bits={trace.flag_bits} current={current[columns.FLAGS]} previous={previous?.[columns.FLAGS]} />
            <div className="registers-grid">
              {GROUPS.map((group) => <RegisterTable key={group.title} group={group} columns={columns} current={current} previous={previous} />)}
            </div>
          </>
        ) : (
          <table className="registers-table registers-history">
            <thead><tr><th scope="col">Step</th><th scope="col">Line</th><th scope="col">Instruction</th>{trace.names.map((name) => <th scope="col" key={name}>{name}</th>)}</tr></thead>
            <tbody>
              {steps.map((item, row) => (
                <tr key={item.step} ref={row === index ? selectedRowRef : null} className={row === index ? 'selected' : ''} onClick={() => go(row)}>
                  <td><button type="button" onClick={() => go(row)} aria-label={`Show step ${item.step}`}>{item.step}</button></td>
                  <td>{item.line ?? ''}</td>
                  <td className="history-instruction">{describe(item)}</td>
                  {item.registers.map((value, column) => (
                    <td key={trace.names[column]} className={row > 0 && steps[row - 1].registers[column] !== value ? 'register-changed' : ''}>{hex(value)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {trace.total_steps > last && <p className="panel-note">Long run: only the first {last - 1} steps and the final state are recorded.</p>}
      </div>
    </div>
  )
}
