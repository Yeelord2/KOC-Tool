"""Reversible KOC II restorations, staged through normal project replacements."""
from dataclasses import dataclass, replace
from pathlib import Path
import struct

from koctool.archive.archive_injection import prepare_replacement, build_archive
from koctool.iso.inventory_reader import IsoImage
from koctool.model.edit_text import EditText
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model import restore_rings, restore_pancrase, restore_pancrase_header, restore_survival, referees, restore_title_match
from koctool.model import pancrase_lines
from koctool.model import boxing_ropes
from koctool.projects.file_replacement import FileReplacement
from koctool.projects.project_replacements import ArchiveEdit

PROFILE = 'SLPM_656.02'
LOGO_ADDRESS = 0x125FB8
# Face-category, Mystery-group and Edit Mode catalogue switches were moved to
# the Edit Mode and Promotion editors; only these switches are staged here.
OPTIONS = (
    ('pancrase_referee', 'Enable Pancrase Referee',
     'Make Soichi Hiroto selectable in Configuration and assign him to Pancrase Survival matches, including with existing game saves.'),
    ('pancrase_fans', 'Enable Pancrase Fan Type',
     'Make Pancrase fans selectable in Configuration, including with existing game saves. Its line in the list '
     'says パンクラスファン.'),
    ('pancrase_rules', 'Enable Pancrase Rules',
     'Make the retained Pancrase rule style selectable in Configuration. Its line in the list says パンクラスルール.'),
    ('pancrase_campaign', 'Restore Pancrase in Match Maker',
     'Restore company selection, the four retained shows, corrected event headers, affiliation logos and five championship mappings. '
     'Missing title-match captions are recreated. The surviving roster differs from the original Pancrase lineup. Experimental; requires emulator testing.'),
    ('pancrase_title_match', 'Restore Pancrase in Title Match',
     'Restore five King of Pancrase titles, their histories, Pancrase rules, Soichi Hiroto and 3D belts. '
     'Unplayed titles start vacant. Belt portrait panels use the Pancrase logo. Requires emulator testing.'),
    ('pancrase_survival', 'Enable Pancrase in Survival Mode',
     'Enable its singles route after populating the opponent list in the Survival Mode Editor. The list must cover every difficulty before this can be enabled.'),
    ('logo', 'Enable Pancrase Logo on Main Menu',
     'Allow the sixth Mode Select logo and background pair.'),
    ('rings', 'Enable Pancrase and WAR Rings',
     'Set both ring availability flags to 00, including when loading an existing game save.'),
    (boxing_ropes.KEY, 'Four evenly spaced ropes — Pancrase / S-1',
     'Use four ropes aligned with these rings’ four turnbuckles. Off by default. Apply, save and rebuild the ISO, '
     'then start a fresh match. Uncheck and apply to restore the original ropes. Experimental: gameplay interactions need testing.'),
)


def logo_enabled(executable):
    offset = executable_offset(executable, LOGO_ADDRESS - 4, 16)
    words = struct.unpack_from('<4I', executable, offset)
    if (words[0] != 0x84C20030 or words[1] not in (0x28420005, 0x28420006) or
            words[2:] != (0x54400004, 0xA4C00032)):
        raise ValueError('The Mode Select logo check is not recognized.')
    return words[1] == 0x28420006


def set_logo_enabled(executable, value):
    if type(value) is not bool:raise ValueError('Invalid main-menu logo setting.')
    logo_enabled(executable)
    result = bytearray(executable)
    struct.pack_into('<I', result, executable_offset(executable, LOGO_ADDRESS, 4),
                     0x28420006 if value else 0x28420005)
    return bytes(result)


def checkbox_state(values):
    return 1 if all(values) else 0 if not any(values) else -1


@dataclass
class Restoration:
    profile: str
    text: EditText | None = None
    executable: bytes = b''
    executable_key: str = ''

    @classmethod
    def open(cls, path, edits, files, *, progress=None):
        if progress:progress("Reading project and game options…",5)
        with IsoImage(path) as iso:
            if iso.serial != PROFILE:return cls(iso.serial)
            entry = next(e for e in iso.entries if e.name == iso.serial)
            value = files.get(entry.path)
            executable = (value.data if isinstance(value, FileReplacement) else
                          Path(value).read_bytes() if value else iso.read_entry(entry))
            if progress:progress("Reading text and menu archive…",20)
            text=EditText.open(iso, edits, files)
            if progress:progress("Checking restoration data…",90)
            return cls(iso.serial, text, executable, entry.path)

    def states(self):
        values, errors = {}, {}
        if self.profile != PROFILE:
            return values, {key:'Available for King of Colosseum II projects.' for key, _, _ in OPTIONS}
        for key, _, _ in OPTIONS:
            try:
                if key in restore_pancrase.KEYS:
                    choices = restore_pancrase.selected(self.executable)
                    if key in ('pancrase_campaign', restore_title_match.KEY):
                        restore_pancrase.captions(self.text.read(1446), self.text.read(1447), True,
                            already_enabled=bool(choices & {'pancrase_campaign', restore_title_match.KEY}))
                    values[key] = (checkbox_state([key in choices, restore_pancrase_header.enabled(self.executable)])
                                   if key == 'pancrase_campaign' else int(key in choices))
                    if key == restore_title_match.KEY:
                        values[key] = checkbox_state([key in choices, restore_title_match.enabled(self.executable)])
                    if key == 'pancrase_referee':
                        assigned=all(line.partition(b'\t')[0]==referees.names(self.executable)[8].encode('cp932') for line in self.text.read(2410).splitlines()[24::30])
                        values[key]=checkbox_state([referees.availability(self.executable)[8]==0,assigned])
                    if key == 'pancrase_rules' and key not in choices and restore_pancrase.rules_override(self.executable) == 0:
                        # Made available by a Match Rules Editor override instead.
                        values[key] = -1
                    if key in pancrase_lines.LINES and key in choices and not pancrase_lines.written(self.text, key):
                        # A choice whose Configuration line is still the disc's empty one (enabled before the
                        # tool wrote it): part done; enabling it again writes the line.
                        values[key] = -1
                elif key == 'pancrase_survival':values[key] = int(restore_survival.enabled(self.executable))
                elif key == 'logo':values[key] = int(logo_enabled(self.executable))
                elif key == 'rings':values[key] = restore_rings.state(self.executable)
                elif key == boxing_ropes.KEY:values[key] = int(boxing_ropes.enabled(self.executable))
                else:raise ValueError('Unknown restoration option.')
            except (ValueError, struct.error, AssertionError) as exc:
                errors[key] = str(exc) or 'The restoration data is not recognized.'
        return values, errors

    def stage(self, settings, archive_edits):
        """Prepare every replacement before installing anything in the project.

        archive_edits is accepted for API compatibility; no other archive is
        rewritten by the current switches.
        """
        if self.profile != PROFILE:raise ValueError('Restoration requires King of Colosseum II.')
        source = self.text
        files = {}
        executable = self.executable
        pancrase = {key:value for key,value in settings.items() if key in restore_pancrase.KEYS}
        if pancrase:
            previously = restore_pancrase.selected(executable)
            executable = restore_pancrase.configure(executable, pancrase)
            if 'pancrase_referee' in pancrase:
                flags=list(referees.values(executable)[1]);flags[8]=255
                executable=referees.configure(executable,flags=flags)
                names=referees.names(executable);data=source.read(2410)
                assigned=all(line.partition(b'\t')[0]==names[8].encode('cp932') for line in data.splitlines()[24::30])
                if pancrase['pancrase_referee'] or assigned:
                    files[2410]=referees.set_pancrase_rules(data,names[8 if pancrase['pancrase_referee'] else 6])
            if 'pancrase_campaign' in pancrase:
                executable = restore_pancrase_header.set_enabled(executable, pancrase['pancrase_campaign'])
            if restore_title_match.KEY in pancrase:
                executable = restore_title_match.set_enabled(executable, pancrase[restore_title_match.KEY])
            caption_keys = {'pancrase_campaign', restore_title_match.KEY}
            if caption_keys & pancrase.keys():
                choices = restore_pancrase.selected(executable)
                files[1446], files[1447] = restore_pancrase.captions(source.read(1446), source.read(1447),
                    bool(choices & caption_keys), already_enabled=bool(previously & caption_keys))
            # (the Configuration screen's line of the fan type / rule style: written when it is a choice, the
            # disc's empty line again when not: model.pancrase_lines)
            for key in pancrase_lines.LINES:
                if key in pancrase:
                    files.update(pancrase_lines.staged(source, key, pancrase[key]))
        for key, value in settings.items():
            if type(value) is not bool:raise ValueError('Choose enabled or disabled for each changed option.')
            if key in restore_pancrase.KEYS:continue
            elif key == 'pancrase_belts':
                # Not offered in OPTIONS (belts belong to the Edit Mode Editor),
                # but retained for verify_pancrase's metadata-preservation check.
                files[source.number] = restore_pancrase.set_belts(files.get(source.number, source.data), value)
            elif key == 'pancrase_survival':
                if value:
                    from koctool.model.survival_opponents import read, wrestlers, validate, ROSTER
                    rows=read(source.read(restore_survival.FILE));names=wrestlers(source.read(ROSTER))
                    for row in rows:
                        if row.path==restore_survival.COURSE:validate(row,names)
                    problem=restore_survival.readiness(rows,source.read(restore_survival.DIFFICULTY))
                    if problem:raise ValueError(problem)
                executable=restore_survival.set_enabled(executable,value)
            elif key == 'rings':executable = restore_rings.set_enabled(executable,value)
            elif key == boxing_ropes.KEY:executable = boxing_ropes.set_enabled(executable,value)
            elif key == 'logo':executable = set_logo_enabled(executable, value)
            else:raise ValueError('Unknown restoration option.')

        changes = dict(source.replacements)
        for number, data in files.items():
            if data == source.read(number):continue
            previous = changes.get(number - 1)
            item = prepare_replacement(source.document, number - 1, data,
                mode='Store uncompressed', path='Restore', game_format=source.game)
            if previous is not None:
                item = replace(previous, data=item.data, uncomp_size=item.uncomp_size,
                               comp_flag=item.comp_flag, asset_data=item.asset_data, path=item.path)
            changes[number - 1] = item

        edits, replacements = {}, {}
        if changes != source.replacements:
            edits[source.iso_key] = ArchiveEdit(source.document, changes, source.game, None, source.baseline)
            replacements[source.iso_key] = build_archive(source.document, changes, source.game)
        if executable != self.executable:replacements[self.executable_key] = FileReplacement(executable)
        return edits, replacements
