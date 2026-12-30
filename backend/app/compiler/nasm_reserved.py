"""Names NASM would misread if a C variable used them as a label.

Instruction mnemonics such as `add` are fine as labels; registers, size
keywords and directives are not. NASM treats all of these case-insensitively.
"""

import re

_WORDS = set("""
    ax bx cx dx ah al bh bl ch cl dh dl si di sp bp cs ds es fs gs ss sil dil spl bpl
    eax ebx ecx edx esi edi esp ebp rax rbx rcx rdx rsi rdi rsp rbp asp ssp osp segr6 segr7 bnd k0
    byte word dword qword tword oword yword zword ptr near far short long to strict nosplit abs rel wrt seg
    rep repe repne repz repnz lock wait nobnd xacquire xrelease
    absolute align alignb bits common cpu default extern float global incbin org required section sectalign
    segment static times use16 use32 use64 struc endstruc istruc iend at
    db dw dd dq dt do dy dz resb resw resd resq rest reso resy resz equ
    a16 a32 a64 o16 o32 o64
""".split())

_NUMBERED = re.compile(r"(?:[ctd]r|st|mm|[xyzt]mm|bnd|k)\d+|r\d+[bdwl]?")


def is_reserved(name: str) -> bool:
    lowered = name.lower()
    return lowered in _WORDS or lowered.startswith("__") or bool(_NUMBERED.fullmatch(lowered))
