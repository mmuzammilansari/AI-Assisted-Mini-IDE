import { getInlineSuggestion } from '../api/compilerApi'

const TYPING_PAUSE = 900
const RETRY_AFTER = 5 * 60 * 1000

let pausedUntil = 0 // shared by all editors: set when the AI service is unavailable

/** Resolves after the pause, or with false as soon as Monaco cancels the request. */
function waitForPause(token) {
  return new Promise((resolve) => {
    const timer = window.setTimeout(() => resolve(true), TYPING_PAUSE)
    token.onCancellationRequested(() => {
      window.clearTimeout(timer)
      resolve(false)
    })
  })
}

/** Registers AI suggestions for C and assembly files. Failures only turn suggestions off for a while. */
export function registerInlineSuggestions(monaco) {
  return monaco.languages.registerInlineCompletionsProvider(['c', 'asm'], {
    async provideInlineCompletions(model, position, context, token) {
      const none = { items: [] }
      const isExplicit = context.triggerKind === monaco.languages.InlineCompletionTriggerKind.Explicit
      if (Date.now() < pausedUntil || !model.getValue().trim()) return none
      if (!isExplicit && !(await waitForPause(token))) return none
      if (token.isCancellationRequested || model.isDisposed()) return none

      const offset = model.getOffsetAt(position)
      const source = model.getValue()
      const controller = new AbortController()
      token.onCancellationRequested(() => controller.abort())
      try {
        const { insert_text: insertText } = await getInlineSuggestion({
          source_before_cursor: source.slice(0, offset),
          source_after_cursor: source.slice(offset),
          line: position.lineNumber,
          column: position.column,
          language: model.getLanguageId(),
        }, controller.signal)
        if (!insertText || token.isCancellationRequested) return none
        return {
          items: [{
            insertText,
            range: new monaco.Range(position.lineNumber, position.column, position.lineNumber, position.column),
          }],
        }
      } catch (error) {
        if (error.name !== 'AbortError') pausedUntil = Date.now() + RETRY_AFTER
        return none
      }
    },
    // Monaco renamed this method; the loader decides which version runs.
    freeInlineCompletions() {},
    disposeInlineCompletions() {},
  })
}
