const INSTRUCTIONS = `aaa aad aam aas adc add and call cbw clc cld cli cmc cmp cmpsb cmpsw cwd daa das dec div hlt idiv imul
  in inc int into iret ja jae jb jbe jc jcxz je jg jge jl jle jmp jna jnae jnb jnbe jnc jne jng jnge jnl jnle jno jnp jns
  jnz jo jp jpe jpo js jz lahf lds lea les lodsb lodsw loop loope loopne loopnz loopz mov movsb movsw mul neg nop not or
  out pop popf push pushf rcl rcr rep repe repne repnz repz ret rol ror sahf sal sar sbb scasb scasw shl shr stc std sti
  stosb stosw sub test xchg xlatb xor`.split(/\s+/)
const DIRECTIVES = 'align bits byte cpu db dw equ org resb resw section segment times word'.split(' ')
const REGISTERS = 'ah al ax bh bl bp bx ch cl cs cx dh di dl ds dx es si sp ss'.split(' ')

/** Monaco has no 8086 language, so this adds highlighting for NASM source. Safe to call repeatedly. */
export function registerAsmLanguage(monaco) {
  if (monaco.languages.getLanguages().some((language) => language.id === 'asm')) return
  monaco.languages.register({ id: 'asm' })
  monaco.languages.setLanguageConfiguration('asm', {
    comments: { lineComment: ';' },
    brackets: [['[', ']'], ['(', ')']],
    autoClosingPairs: [{ open: '[', close: ']' }, { open: '(', close: ')' }, { open: '"', close: '"' }, { open: "'", close: "'" }],
  })
  monaco.languages.setMonarchTokensProvider('asm', {
    ignoreCase: true,
    instructions: INSTRUCTIONS,
    directives: DIRECTIVES,
    registers: REGISTERS,
    tokenizer: {
      root: [
        [/;.*$/, 'comment'],
        [/'[^']*'?|"[^"]*"?|`[^`]*`?/, 'string'],
        [/\b(0x[\da-f]+|\d[\da-f]*h|[01]+b|\d+)\b/, 'number'],
        [/[a-z_.$][\w.$]*(?=:)/, 'tag'],
        [/[a-z_.$][\w.$]*/, { cases: { '@instructions': 'keyword', '@directives': 'keyword', '@registers': 'type', '@default': 'identifier' } }],
      ],
    },
  })
}
