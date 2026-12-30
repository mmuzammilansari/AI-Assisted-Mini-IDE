import { useState } from 'react'
import { Copy, Download } from 'lucide-react'

export default function AssemblyPanel({ assembly }) {
  const [notice, setNotice] = useState('')
  const lines = assembly ? assembly.trimEnd().split('\n') : []
  const renderLine = (line) => {
    const match = line.match(/^(\s*)([A-Za-z_.][\w.]*:?)(.*)$/)
    if (!match) return line || ' '
    return (
      <>
        <span>{match[1]}</span>
        <span className="assembly-opcode">{match[2]}</span>
        <span className="assembly-operands">{match[3]}</span>
      </>
    )
  }

  const copyAssembly = async () => {
    try {
      await navigator.clipboard.writeText(assembly)
      setNotice('Assembly copied')
    } catch (error) {
      console.error('Could not copy the generated assembly.', error)
      setNotice('Clipboard access failed. Allow clipboard access and try again.')
    }
  }

  const downloadAssembly = () => {
    try {
      const blob = new Blob([assembly], { type: 'text/plain;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'main.asm'
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 0)
      setNotice('main.asm downloaded')
    } catch (error) {
      console.error('Could not download the generated assembly.', error)
      setNotice('Could not create the assembly download.')
    }
  }

  return (
    <div className="assembly-panel">
      <div className="assembly-toolbar">
        <span className="local-badge">NASM · 8086 · .COM</span>
        <span className="panel-spacer" />
        {notice && <span className="assembly-notice" role="status">{notice}</span>}
        <button type="button" className="assembly-action" onClick={copyAssembly} disabled={!assembly} title="Copy assembly" aria-label="Copy assembly"><Copy size={13} /></button>
        <button type="button" className="assembly-action" onClick={downloadAssembly} disabled={!assembly} title="Download main.asm" aria-label="Download main.asm"><Download size={13} /></button>
      </div>
      <div className="assembly-scroll">
        {assembly ? (
          <ol className="assembly-lines" aria-label="Generated 8086 assembly">
            {lines.map((line, index) => (
              <li key={`${index}-${line}`} className={line.trimStart().startsWith(';') ? 'assembly-comment' : 'assembly-instruction'}>
                <code>{renderLine(line)}</code>
              </li>
            ))}
          </ol>
        ) : (
          <div className="empty-panel"><span>No assembly generated yet</span></div>
        )}
      </div>
    </div>
  )
}
