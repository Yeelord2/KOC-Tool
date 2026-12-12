"""Native neutral stances: II 25D498, Red 1507D8/1D675C, Green 151880/1E4F9C."""
from koctool.model.move_preview import Clip


def stance_clip(source,state):
    assets=source.assets
    row=assets.category(1)[state.choices.get(1,0)]
    stance=int(row['source'])
    if not 0<=stance<13:raise ValueError('This stance has no native animation.')
    if assets.profile=='SLPM_656.02':
        from koctool.model.move_animation_data import ModernMoves
        from koctool.model.wrestler_audio import read_archive_entries
        directory=ModernMoves(source);identity=directory.move(0,0xc2+stance).animations[0]
        raw=read_archive_entries(source.path,'KC2FIRE.MVS',(0x208a+identity,),source.edits,source.files)[0]
        return Clip(row['name'],raw,False,0,directory.metadata[16+16*identity:32+16*identity])
    from koctool.codecs.motion_bundle import split
    bank=split(assets.text.read(1479 if assets.profile=='SLPM_652.06' else 1099))
    return Clip(row['name'],bank[0x9d+stance],True,0)
