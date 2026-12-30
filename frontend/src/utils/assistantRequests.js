import { askAssistant, BackendError, compileSource } from '../api/compilerApi'

const MAX_HISTORY = 10

const fence = (code, language) => `\`\`\`${language}\n${code.trim()}\n\`\`\``

function selectionNote(context) {
  const range = context?.selectedCode ? context.range : null
  return range ? `\n\nThe student selected lines ${range.startLineNumber} to ${range.endLineNumber} of the source. Focus on them.` : ''
}

async function explainAssembly(compilation, context) {
  const ownSource = context?.language === 'asm' ? context.source : ''
  if (!ownSource?.trim() && !compilation?.assembly) {
    throw new BackendError('There is no generated assembly yet. Use Compile and Run first, then ask again.')
  }
  const { answer, lines } = await askAssistant({
    type: 'explain-assembly',
    ...(ownSource?.trim()
      ? { source: '', assembly: ownSource, language: 'asm' }
      : { source: compilation.source, assembly: compilation.assembly, language: compilation.language }),
  })
  const notes = lines.map((line) => `- Line ${line.line_number}: \`${line.assembly}\` ${line.explanation}`)
  return [answer, notes.join('\n')].filter(Boolean).join('\n\n')
}

/** Uses real compiler diagnostics; falls back to a review when the code compiles. */
async function findErrors(source, context, prompt) {
  const { language } = context
  const { diagnostics, assembly } = await compileSource(source, context.fileName, language)
  const errors = diagnostics.filter((item) => item.severity === 'error')
  if (!errors.length) {
    const { answer } = await askAssistant({
      source,
      assembly,
      diagnostics,
      language,
      prompt: `${prompt}. The PEGASUS compiler reports no errors, so look for logic mistakes and runtime problems.${selectionNote(context)}`,
    })
    return answer
  }
  const [first, ...others] = errors
  const { answer, suggested_fix: fix } = await askAssistant({ type: 'explain-error', source, assembly, language, diagnostic: first })
  return [
    `### Line ${first.line}: ${first.message} (${first.code})`,
    answer,
    fix.trim() && `Suggested fix:\n\n${fence(fix, language)}`,
    others.length && `Other errors:\n\n${others.map((item) => `- Line ${item.line}: ${item.message} (${item.code})`).join('\n')}`,
  ].filter(Boolean).join('\n\n')
}

/** Answer one assistant request with Markdown text. Rejects with a BackendError. */
export async function answerRequest({ prompt, intent, context }, { compilation, messages = [] }) {
  if (intent === 'assembly') return explainAssembly(compilation, context)

  const source = context?.source || context?.code || ''
  if (intent === 'errors' && ['c', 'asm'].includes(context?.language) && source.trim()) return findErrors(source, context, prompt)

  const isCompiled = compilation?.source === source
  const { answer } = await askAssistant({
    prompt: `${prompt}${selectionNote(context)}`,
    source,
    language: context?.language === 'asm' ? 'asm' : 'c',
    assembly: isCompiled ? compilation.assembly : '',
    diagnostics: isCompiled ? compilation.diagnostics : [],
    history: messages
      .filter((message) => message.text && !message.pending && !message.error)
      .slice(-MAX_HISTORY)
      .map(({ role, text }) => ({ role, text })),
  })
  return answer
}
