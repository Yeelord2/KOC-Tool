"""A small assembler for the PS2 EE (R5900), for the tool's own routines in a game's executable: the integer,
load / store, branch and COP1 instructions the routines use, labels (two passes) and absolute targets.

    words = assemble('''
        lw    a0, -23516(gp)
    again:
        addiu a0, a0, 1
        bne   a0, zero, again
        nop
    ''', origin=0x174F70)

Operands: registers by name (``$`` optional), f0-f31, immediates in decimal or 0x hex (negative too), memory
``offset(base)``, branch and jump targets a label or an address. ``move rd, rs`` is ``daddu`` (as the game's
compiler writes it), ``li rt, n`` one ``addiu`` (n must fit 16 bits signed) or ``ori`` (0..65535), ``b`` is
``beq zero, zero``. ``%hi(n)`` / ``%lo(n)`` give the halves of an address for ``lui`` + a signed offset.
"""
import re
import struct

REGISTERS = {name: n for n, name in enumerate((
    'zero', 'at', 'v0', 'v1', 'a0', 'a1', 'a2', 'a3', 't0', 't1', 't2', 't3', 't4', 't5', 't6', 't7',
    's0', 's1', 's2', 's3', 's4', 's5', 's6', 's7', 't8', 't9', 'k0', 'k1', 'gp', 'sp', 'fp', 'ra'))}
SPECIAL = {'sll': 0x00, 'srl': 0x02, 'sra': 0x03, 'sllv': 0x04, 'srlv': 0x06, 'srav': 0x07, 'jr': 0x08,
           'jalr': 0x09, 'movz': 0x0A, 'movn': 0x0B, 'mfhi': 0x10, 'mflo': 0x12, 'mult': 0x18, 'multu': 0x19,
           'div': 0x1A, 'divu': 0x1B, 'addu': 0x21, 'subu': 0x23, 'and': 0x24, 'or': 0x25, 'xor': 0x26,
           'nor': 0x27, 'slt': 0x2A, 'sltu': 0x2B, 'daddu': 0x2D, 'dsubu': 0x2F, 'dsll': 0x38, 'dsrl': 0x3A,
           'dsra': 0x3B, 'dsll32': 0x3C, 'dsrl32': 0x3E, 'dsra32': 0x3F}
IMMEDIATE = {'addiu': 0x09, 'slti': 0x0A, 'sltiu': 0x0B, 'andi': 0x0C, 'ori': 0x0D, 'xori': 0x0E,
             'daddiu': 0x19}
MEMORY = {'lb': 0x20, 'lh': 0x21, 'lw': 0x23, 'lbu': 0x24, 'lhu': 0x25, 'lwu': 0x27, 'sb': 0x28, 'sh': 0x29,
          'sw': 0x2B, 'ld': 0x37, 'sd': 0x3F, 'lwc1': 0x31, 'swc1': 0x39}
BRANCH2 = {'beq': 0x04, 'bne': 0x05, 'beql': 0x14, 'bnel': 0x15}
BRANCH1 = {'blez': (0x06, 0), 'bgtz': (0x07, 0), 'blezl': (0x16, 0), 'bgtzl': (0x17, 0),
           'bltz': (0x01, 0), 'bgez': (0x01, 1), 'bltzl': (0x01, 2), 'bgezl': (0x01, 3)}
FLOAT3 = {'add.s': 0x00, 'sub.s': 0x01, 'mul.s': 0x02, 'div.s': 0x03}
FLOAT2 = {'mov.s': (0x10, 0x06), 'neg.s': (0x10, 0x07), 'abs.s': (0x10, 0x05), 'cvt.w.s': (0x10, 0x24),
          'cvt.s.w': (0x14, 0x20)}
COMPARE = {'c.eq.s': 0x32, 'c.lt.s': 0x34, 'c.le.s': 0x36}
BC1 = {'bc1f': 0, 'bc1t': 1, 'bc1fl': 2, 'bc1tl': 3}


class AsmError(ValueError):
    pass


def _reg(text):
    name = text.strip().lstrip('$')
    if name not in REGISTERS:
        raise AsmError(f'not a register: {text!r}')
    return REGISTERS[name]


def _freg(text):
    m = re.fullmatch(r'\$?f(\d+)', text.strip())
    if not m or not 0 <= int(m.group(1)) < 32:
        raise AsmError(f'not a float register: {text!r}')
    return int(m.group(1))


def _number(text, symbols):
    text = text.strip()
    m = re.fullmatch(r'%(hi|lo)\((.+)\)', text)
    if m:
        value = _number(m.group(2), symbols)
        lo = value & 0xFFFF
        lo = lo - 0x10000 if lo & 0x8000 else lo
        return lo if m.group(1) == 'lo' else ((value - lo) >> 16) & 0xFFFF
    if text in symbols:
        return symbols[text]
    try:
        return int(text, 0)
    except ValueError:
        raise AsmError(f'not a number or label: {text!r}') from None


def _signed16(value, line):
    if not -0x8000 <= value <= 0x7FFF:
        raise AsmError(f'immediate out of range in {line!r}')
    return value & 0xFFFF


def _lines(text):
    for raw in text.splitlines():
        line = raw.split('#', 1)[0].strip()
        while line:
            m = re.match(r'^([A-Za-z_.][\w.]*):\s*(.*)$', line)
            if m:
                yield m.group(1), None
                line = m.group(2).strip()
                continue
            yield None, line
            break


def assemble(text, origin, symbols=None):
    """Assemble ``text`` placed at address ``origin``: bytes (little-endian words)."""
    symbols = dict(symbols or {})
    statements, at = [], origin
    for label, line in _lines(text):
        if label is not None:
            if label in symbols:
                raise AsmError(f'label twice: {label}')
            symbols[label] = at
            continue
        statements.append((at, line))
        at += 4
    return b''.join(struct.pack('<I', _encode(line, address, symbols)) for address, line in statements)


def _encode(line, at, symbols):
    parts = line.split(None, 1)
    op = parts[0].lower()
    args = [a.strip() for a in parts[1].split(',')] if len(parts) > 1 else []

    def target(text):
        value = _number(text, symbols)
        offset = (value - at - 4) >> 2
        if not -0x8000 <= offset <= 0x7FFF:
            raise AsmError(f'branch too far in {line!r}')
        return offset & 0xFFFF

    def memory(text):
        m = re.fullmatch(r'(.*)\((\$?\w+)\)', text.strip())
        if not m:
            raise AsmError(f'not a memory operand: {text!r}')
        return _signed16(_number(m.group(1) or '0', symbols), line), _reg(m.group(2))
    if op == 'nop':
        return 0
    if op == 'move':
        return (_reg(args[1]) << 21) | (_reg(args[0]) << 11) | 0x2D
    if op == 'li':
        value = _number(args[1], symbols)
        if -0x8000 <= value <= 0x7FFF:
            return (0x09 << 26) | (_reg(args[0]) << 16) | (value & 0xFFFF)
        if 0 <= value <= 0xFFFF:
            return (0x0D << 26) | (_reg(args[0]) << 16) | value
        raise AsmError(f'li needs lui: {line!r}')
    if op == 'b':
        return (0x04 << 26) | target(args[0])
    if op == 'lui':
        value = _number(args[1], symbols)
        if not 0 <= value <= 0xFFFF:
            raise AsmError(f'lui immediate out of range: {line!r}')
        return (0x0F << 26) | (_reg(args[0]) << 16) | value
    if op in ('j', 'jal'):
        return ((2 if op == 'j' else 3) << 26) | ((_number(args[0], symbols) >> 2) & 0x3FFFFFF)
    if op in ('sll', 'srl', 'sra', 'dsll', 'dsrl', 'dsra', 'dsll32', 'dsrl32', 'dsra32'):
        return (_reg(args[1]) << 16) | (_reg(args[0]) << 11) | ((_number(args[2], symbols) & 31) << 6) | SPECIAL[op]
    if op in ('sllv', 'srlv', 'srav'):
        return (_reg(args[2]) << 21) | (_reg(args[1]) << 16) | (_reg(args[0]) << 11) | SPECIAL[op]
    if op == 'jr':
        return (_reg(args[0]) << 21) | SPECIAL[op]
    if op in ('mfhi', 'mflo'):
        return (_reg(args[0]) << 11) | SPECIAL[op]
    if op in ('div', 'divu'):
        return (_reg(args[0]) << 21) | (_reg(args[1]) << 16) | SPECIAL[op]
    if op in ('mult', 'multu'):
        if len(args) == 2:
            args = ['zero', *args]
        return (_reg(args[1]) << 21) | (_reg(args[2]) << 16) | (_reg(args[0]) << 11) | SPECIAL[op]
    if op in SPECIAL:
        return (_reg(args[1]) << 21) | (_reg(args[2]) << 16) | (_reg(args[0]) << 11) | SPECIAL[op]
    if op in IMMEDIATE:
        value = _number(args[2], symbols)
        if op in ('andi', 'ori', 'xori'):
            if not 0 <= value <= 0xFFFF:
                raise AsmError(f'immediate out of range in {line!r}')
            value &= 0xFFFF
        else:
            value = _signed16(value, line)
        return (IMMEDIATE[op] << 26) | (_reg(args[1]) << 21) | (_reg(args[0]) << 16) | value
    if op in MEMORY:
        offset, base = memory(args[1])
        rt = _freg(args[0]) if op in ('lwc1', 'swc1') else _reg(args[0])
        return (MEMORY[op] << 26) | (base << 21) | (rt << 16) | offset
    if op in BRANCH2:
        return (BRANCH2[op] << 26) | (_reg(args[0]) << 21) | (_reg(args[1]) << 16) | target(args[2])
    if op in BRANCH1:
        code, rt = BRANCH1[op]
        return (code << 26) | (_reg(args[0]) << 21) | (rt << 16) | target(args[1])
    if op in ('mtc1', 'mfc1'):
        return (0x11 << 26) | ((4 if op == 'mtc1' else 0) << 21) | (_reg(args[0]) << 16) | (_freg(args[1]) << 11)
    if op in FLOAT3:
        return (0x11 << 26) | (0x10 << 21) | (_freg(args[2]) << 16) | (_freg(args[1]) << 11) | (_freg(args[0]) << 6) | FLOAT3[op]
    if op in FLOAT2:
        fmt, fn = FLOAT2[op]
        return (0x11 << 26) | (fmt << 21) | (_freg(args[1]) << 11) | (_freg(args[0]) << 6) | fn
    if op in COMPARE:
        return (0x11 << 26) | (0x10 << 21) | (_freg(args[1]) << 16) | (_freg(args[0]) << 11) | COMPARE[op]
    if op in BC1:
        return (0x11 << 26) | (0x08 << 21) | (BC1[op] << 16) | target(args[0])
    raise AsmError(f'unknown instruction: {line!r}')
