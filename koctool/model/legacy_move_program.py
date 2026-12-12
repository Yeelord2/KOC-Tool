"""Bounded inspection of Red/Green native move bytecode and direct assets.

Red 1D4AF8 dispatches eight-byte instructions through the opcode table at
297AF0. Opcode 1 queues a sixteen-byte animation parameter, not another
program. Opcodes 20/21 reference forty-byte attack definitions. The caller
must treat other instructions and branch flags as unresolved dependencies.
This reader does not compile or install a playable move.
"""
from dataclasses import dataclass
import struct
from koctool.model.wrestler_legacy_moves import script_tables
from koctool.model.edit_text_catalogue import executable_offset

@dataclass(frozen=True)
class Instruction:
    address:int
    opcode:int
    flags:int
    jump:int
    actor_state:int
    payload:int
    data:bytes=b''

    @property
    def actor(self):return self.opcode>>6

    @property
    def operation(self):return self.opcode&63

@dataclass(frozen=True)
class Program:
    instructions:tuple
    unresolved:tuple

    @property
    def clips(self):
        # The low byte of parameter +8 selects the native motion bank.
        return tuple(dict.fromkeys((struct.unpack_from('<H',i.data,8)[0]&255,
            struct.unpack_from('<H',i.data)[0]) for i in self.instructions if i.operation==1))

    @property
    def attack_definitions(self):
        return tuple(dict.fromkeys(i.data for i in self.instructions if i.operation in (20,21)))


def inspect(assets,kind,group,identity,*,preview=False):
    if assets.profile not in ('SLPM_651.76','SLPM_652.06'):
        raise ValueError('Native bytecode applies to Red and Green moves.')
    disc='green' if assets.profile=='SLPM_652.06' else 'red'
    table=script_tables()[disc].get(f'{kind}:{group}')
    if not table:raise ValueError(f'No verified native program selector for move family {kind}:{group}.')
    from koctool.model.legacy_move_pool import resolve_table
    table=resolve_table(assets.executable,assets.profile,table)
    if not 0<=identity<=255:raise ValueError('A legacy move ID must fit its native byte field.')
    def read(address,size):
        offset=executable_offset(assets.executable,address,size)
        return assets.executable[offset:offset+size]
    address=struct.unpack('<I',read(table+4*identity,4))[0]
    return inspect_address(assets,address,preview=preview)


def inspect_address(assets,address,*,preview=False):
    """Read a bounded executable program, including a verified deferred target."""
    def read(address,size):
        offset=executable_offset(assets.executable,address,size)
        return assets.executable[offset:offset+size]
    if not address:raise ValueError('The native move program pointer is empty.')
    instructions=[];unresolved=[];seen=set()
    for _ in range(128):
        if address in seen:
            unresolved.append('Program loop needs explicit state-machine conversion.');break
        seen.add(address)
        opcode,flags,jump,state,pointer=struct.unpack('<4BI',read(address,8));operation=opcode&63
        if operation>36:raise ValueError('The move selector does not reference a recognized native program.')
        payload=read(pointer,16 if operation==1 else 40) if operation in (1,20,21) else b''
        instructions.append(Instruction(address,opcode,flags,jump,state,pointer,payload))
        if opcode>>6>2:unresolved.append('The instruction actor selector is not verified.')
        if operation not in (1,20,21,36):unresolved.append(f'Native opcode {operation} needs payload and behavior conversion.')
        if operation==1 and struct.unpack_from('<H',payload,8)[0]&255>=67:
            raise ValueError('An animation parameter references an absent native motion bank.')
        if flags&~8 or operation==24:
            unresolved.append('Program branching needs explicit state-machine conversion.')
            # Red dispatch 1D4C44/68: these gates choose between the
            # following animation block and a later escape/state branch.
            # A read-only preview may show the first block. Import/conversion
            # readers remain conservative; no gameplay bytecode is changed.
            # Orientation (18/31), ring-position (29), and actor-state (2)
            # tests likewise lead straight into a bounded authored clip block.
            # Red handlers 1D5B10 / 1D6328 / 1D5E18 / 1D4FB8 return condition
            # results, not program pointers. Preview the fall-through path;
            # the conservative conversion reader still stops at each gate.
            if not (preview and (operation,flags) in
                    ((24,2),(22,1),(6,2),(18,2),(31,2),(29,2),(2,2))):break
        if flags&8 or operation==36:break
        address+=8
    else:raise ValueError('The move program exceeds the bounded instruction reader.')
    return Program(tuple(instructions),tuple(dict.fromkeys(unresolved)))


def resolve(details,index,value,values):
    """Resolve saved selectors through the same native family rules as preview."""
    category,selector,group,dependency,_,_,limit=details.move_rows[index][1]
    if category<0 or 112<=index<122:raise ValueError('This clutch selector needs its own dependent-family conversion.')
    kind=details.move_kinds[category][selector]
    if group==112:
        group=0 if dependency==-1 else 22 if dependency==-2 else values[f'move.{dependency}']&255
    matches=[(i,row) for i,row in enumerate(details.move_catalog)
        if row[1]==kind and row[2]==group and abs(row[3])&255==value and row[4]<=limit]
    if not matches:raise ValueError('The source move is absent from its native family catalogue.')
    record,row=matches[-1];kind=abs(row[1]);identity=row[3]
    if kind>=32:raise ValueError('The native selector for this move family is not yet verified.')
    if identity<0:
        data=details.assets.text.read(10 if details.assets.profile=='SLPM_652.06' else 9)
        reverse=struct.unpack_from('<b',data,16+record*64+58)[0]
        kind|=0x4000 if reverse==-1 else 0x8000
        identity=abs(identity) if reverse in (-1,0) else 0
    if kind&0x3FFF==10 and group==2:group=0
    return kind,group,identity
