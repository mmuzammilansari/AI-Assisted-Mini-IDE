const languagesByExtension = {
  '.c': 'c',
  '.h': 'c',
  '.cc': 'cpp',
  '.cpp': 'cpp',
  '.cxx': 'cpp',
  '.hpp': 'cpp',
  '.py': 'python',
  '.asm': 'asm',
  '.nasm': 'asm',
  '.s': 'asm',
}

export function detectLanguage(name) {
  const extension = name.toLowerCase().match(/\.[^.]+$/)?.[0]
  return languagesByExtension[extension] || 'plaintext'
}
