"""Resolve named native moves before compiling any missing cross-game assets."""
import struct
from koctool.model.wrestler_import_conversion import normal
from koctool.model.wrestler_import_modern import group_for
from koctool.model.move_animation_data import ModernMoves
from koctool.model.modern_move_transfer import name_record,append_name,append_definition
from koctool.model.wrestler_import import stage_text
from koctool.model.wrestler_additions import defaults


class CrossMoveTransfer:
    def __init__(self,source,target,proposal,cancelled,progress):
        self.source=source;self.target=target;self.proposal=proposal
        self.cancelled=cancelled;self.progress=progress;self.mapped={}

    def map(self,sd,td,si,ti,sv,tv,name):
        if self.cancelled.is_set():raise InterruptedError('Import cancelled.')
        if not td.modern:
            # A missing taunt has a verified native queue/reset form. Other
            # move types still require their own attack and branch compiler.
            if group_for(sd,sv,si)!=46:return None
            category,selector,group,_,_,_,_=td.move_rows[ti][1]
            if (td.move_kinds[category][selector],group)!=(7,0):return None
            key=('legacy-taunt',sv[f'move.{si}'])
            if key in self.mapped:return self.mapped[key]
            from koctool.model.legacy_taunt_transfer import add_taunt
            try:value=add_taunt(self.source,self.target,sv[f'move.{si}'],self.proposal,self.cancelled)
            except ValueError as exc:
                self.proposal.add('Move conversion',sv[f'move.{si}'],name,'Blocked',None,str(exc));return None
            from koctool.model.wrestler_records import WrestlerRecords
            fresh=WrestlerRecords(self.target.assets).details
            td.move_catalog=fresh.move_catalog
            self.mapped[key]=value
            return value
        group=group_for(td,tv,ti);key=(group,normal(name))
        if key in self.mapped:return self.mapped[key]
        if td.move_rows[ti][3]==4:return None
        moves=ModernMoves(self.target);candidates=[]
        for g,choices in enumerate(td.move_options,1):
            for identity,label in choices:
                if normal(label)!=normal(name):continue
                move=moves.move(g,identity)
                candidates.append((g,identity,move))
        # The destination family already has this name (the caller's unique
        # in-family match failed, so it is ambiguous there). Appending another
        # copy would only add a further duplicate.
        if any(g==group for g,_,_ in candidates):return None
        # A name is only a link. Distinct native definitions with the same name
        # remain ambiguous; do not pick whichever catalogue row happens first.
        signatures={(m.data,m.flags,m.animations) for _,_,m in candidates}
        if len(signatures)!=1:return None
        sg,identity,move=candidates[0]
        if (sg,identity) in ((1,106),(59,9),(75,25),(75,26)):return None
        a=self.target.assets
        count,_=struct.unpack_from('<2h',moves.data,16+4*group)
        source_count,_=struct.unpack_from('<2h',moves.data,16+4*sg)
        edit_row,edit_name=name_record(a.text.read(2009),sg-1,identity)
        run_row,run_name=name_record(a.text.read(2012),sg,identity,runtime=True,count=source_count)
        outputs=[] 
        for baseline in (False,True):
            read=lambda n:defaults(a.text,n) if baseline else a.text.read(n)
            if struct.unpack_from('<h',read(2007),16+4*group)[0]!=count:
                raise ValueError('Move creation baseline has a different family count.')
            files={}
            files[2009],_=append_name(read(2009),group-1,count,edit_row,edit_name,count)
            files[2012],name_id=append_name(read(2012),group,count,run_row,run_name,count,runtime=True)
            files[2007],new_id=append_definition(read(2007),group,move.data,move.flags,move.animations,name_id)
            if new_id!=count:raise ValueError('Move catalogue IDs do not agree.')
            outputs.append(files)
        stage_text(a,outputs[0],outputs[1])
        from koctool.model.wrestler_records import WrestlerRecords
        td.move_options=WrestlerRecords(a).details.move_options
        verified=ModernMoves(self.target).move(group,count)
        if verified!=move:raise ValueError('Native move reuse changed its definition or animation list.')
        self.mapped[key]=count
        self.proposal.add('Moves',sv[f'move.{si}'],name,'Add',count,
            f'Reuse the unique existing II native move from family {sg:04X}: its complete definition, actor/phase animations and both names are added to family {group:04X}. No duplicate animation assets.')
        return count

