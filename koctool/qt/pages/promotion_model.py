"""Field-level promotion drafts on top of ``StableRecords`` (no UI code).

The Promotions page edits a *working* ``StableRecords`` so the widgets show the
result immediately, and records every edit as a field-level intent:

    ('name', names_file, stable)          -> final promotion name (game text)
    ('logo', names_file, stable)          -> logo selector
    ('availability', names_file, stable)  -> availability flag
    ('order', names_file)                 -> stable ids in display order
    ('group', bank_key, stable)           -> ((member id, parent), ...) in slot order
    ('image', logo_index)                 -> imported logo texture bytes
    ('logos', None)                       -> the logos in their new order (their indexes now; None: a new one)
    ('call', row, announcer)              -> KOC II: the KC2FIRE.AFS entry a promotion call is read from
    ('call_audio', entry)                 -> KOC II: a stock KC2FIRE.AFS entry's recording again (ADX bytes)
    ('call_import', row, announcer)       -> KOC II: an imported call (ADX bytes), a KC2FIRE.AFS file of its own
    ('removed', names_file)               -> the promotions the project added, taken out again: their IDs as the
                                             session loaded them (replayed before 'add', the highest first)

``replay`` re-applies those intents to a model freshly opened from the current
session (the rebase used by Apply), so another editor applying first never
blocks these drafts. Legacy StableEditor instead compared whole-archive tokens
and refused to save.
"""
import copy

from koctool.iso.inventory_reader import IsoImage
from koctool.model import promotion_logos as logo_model
from koctool.model.availability_values import unlock_values, valid_flag
from koctool.model.edit_text import EditText, game_name
from koctool.model.stable_records import StableRecords, rename_stable_files

NAME, LOGO, AVAILABILITY, ORDER, GROUP, IMAGE = 'name', 'logo', 'availability', 'order', 'group', 'image'
ADD = 'add'          # (ADD, names file): the promotion table's row count (added promotions get new IDs)
RETIRED = 'retired'  # (RETIRED, names file): True once KOC II's 引退 is the last row again (StableRecords.RETIRED)
LOGOS = 'logos'      # (LOGOS, None): KOC II's logos in their new order (logo_picker: more than the disc's 62)
CALL = 'call'        # (CALL, row, announcer): KOC II's promotion calls (model.promotion_calls), staged by ``stage``
CALL_AUDIO = 'call_audio'   # (CALL_AUDIO, KC2FIRE.AFS entry): a stock recording given back to the disc (a reset)
CALL_IMPORT = 'call_import'  # (CALL_IMPORT, row, announcer): an imported call (ADX), staged as a file of its own
CALL_ROUTING = 'call_routing'  # (CALL_ROUTING, 2001): repair stale no-company routes without replacing audio
REMOVED = 'removed'  # (REMOVED, names file): added promotions taken out again (their IDs when the session loaded)
KIND_ORDER = {LOGOS: -4, RETIRED: -3, REMOVED: -2, ADD: -1, NAME: 0, ORDER: 1, LOGO: 2, AVAILABILITY: 3, GROUP: 4,
              IMAGE: 5, CALL: 6, CALL_AUDIO: 7, CALL_IMPORT: 8, CALL_ROUTING: 9}

SCENARIO_NOTE = ('This is the full scenario pool. Each show selects from it using show eligibility, group limits and '
                 'current champions; the available roster can vary between campaigns.')


def original_source(source):
    """The ISO's own promotion tables (created wrestlers keep their stored defaults)."""
    from koctool.model.wrestler_additions import default_files
    clone = copy.copy(source)
    clone.document = source.original_document
    clone.executable = None                  # (the disc's logos: its own 62)
    clone._decoded_cache = {}
    clone.install(default_files(source))
    return clone


def _availability_layout(modern):
    return (40, 39, 1) if modern else (48, 44, 2)


def availability_state(flag, modern):
    """1 = always available, 0 = hidden, -1 = game unlock (native gate semantics)."""
    hidden = flag in (2, 3) if modern else bool(flag & 0x8000) or flag == 2
    return 0 if hidden else 1 if flag in (0, 1) else -1


AVAILABILITY_LABELS = {1: 'Available', 0: 'Hidden', -1: 'Unlockable'}
AVAILABILITY_MARKS = {1: '☑', 0: '☐', -1: '▣'}


class PromotionData:
    """Loaded promotion tables for one project state plus the ISO defaults."""

    def __init__(self, source, *, logos=True, progress=None):
        self.source = source
        self.profile = source.profile
        self.records = StableRecords(source)          # working copy (UI edits)
        self.base = StableRecords(source)             # session state at load (draft baseline)
        self.modern = self.records.modern
        self.spec = logo_model.SPECS[self.profile]
        self.logos = logo_model.logo_bank(source)     # (KOC II: the project's count and files, from its executable)
        self.executable = getattr(source, 'executable', None)
        # (as the session loaded them: a working state rebuilt from the drafts starts from these — LOGOS changes both)
        self.base_logos, self.base_executable = self.logos, self.executable
        self.original_executable = getattr(source, 'original_executable', None) or self.executable
        self.executable_key = getattr(source, 'executable_key', None)
        self._original = None
        self._base_groups = {}
        self._original_groups = {}
        # {names file: [IDs as the session loaded them]}: added promotions taken out of the working tables (REMOVED)
        self.removed = {}
        self.logo_images = []
        if logos:
            self.logo_images = logo_model.load_logos(source, progress=progress)
        self.logo_payloads = {i: self.records.read(self.logos.numbers[i]) for i in range(len(self.logo_images))}
        self.context = (None, {}, {})               # (iso path, archive edits, replaced files) it was read from
        # KOC II's promotion calls as the project has them, and as the disc does (promotion_calls)
        self.calls = self.original_calls = self.call_rows = None
        from koctool.model import promotion_calls
        if promotion_calls.supported(self.profile) and self.executable is not None:
            try:
                self.calls = promotion_calls.table(self.executable)
                self.call_rows = promotion_calls.remap(self.executable)
                self.original_calls = promotion_calls.table(self.original_executable)
                self.announcers = promotion_calls.announcers(self.executable)
            except (ValueError, IndexError):
                self.calls = self.original_calls = self.call_rows = None
        # every recording that names a promotion, by announcer (the disc's developer files name them)
        self.call_names = {n: [] for n in range(4)}
        self.call_files = {}
        if self.calls is not None:
            try:
                header = source.read(promotion_calls.HEADER + 1)
                self.call_names = promotion_calls.catalogue(source.read(promotion_calls.SCRIPT + 1), header)
                self.call_files = promotion_calls.file_names(header)
            except (ValueError, IndexError, KeyError):
                pass

    @classmethod
    def open(cls, iso_path, edits, files, *, logos=True, progress=None):
        if progress:
            progress('Reading promotion and roster tables…', 5)
        with IsoImage(iso_path) as iso:
            source = EditText.open(iso, edits, files)
            if source.executable is not None:       # (the disc's own, and where the project keeps its own)
                entry = next(e for e in iso.entries if e.name == iso.serial)
                source.executable_key = entry.path
                source.original_executable = iso.read_entry(entry)
        data = cls(source, logos=logos, progress=progress)
        data.context = (iso_path, dict(edits), dict(files))
        return data

    # ------------------------------------------------------------------ calls
    def call_base(self, row, announcer):
        """Promotion ``row``'s call for ``announcer`` as the project has it (0: none — a promotion added since the
        session loaded). The executable's rows are the loaded IDs: a promotion taken out moves the later ones up."""
        loaded = self.base_ids(self.names_bank(2001)).get(row)
        return self.calls[loaded][announcer] if loaded is not None and loaded < len(self.calls) else 0

    def call_disc(self, row, announcer):
        """As the disc has it (0 past the disc's 19 rows)."""
        return self.original_calls[row][announcer] if row < len(self.original_calls) else 0

    def call(self, drafts, row, announcer):
        """The KC2FIRE.AFS entry promotion-call ``row`` is read from for ``announcer``, drafts included (0: none)."""
        return drafts.get((CALL, row, announcer), self.call_base(row, announcer))

    def retired_id(self, records=None):
        """引退's promotion ID in the regular roster (StableRecords.RETIRED: the table's last row)."""
        records = records or self.records
        stables = records.stables(self.names_bank(2001))
        retired = records._retired(stables)
        return retired.id if retired is not None else len(stables) - 1

    def call_file(self, entry):
        """A KC2FIRE.AFS entry's file name (ks0006.adx), as the disc's header names it."""
        return self.call_files.get(entry, f'entry {entry}')

    def call_replaced(self, entry):
        """Whether the project replaces KC2FIRE.AFS entry ``entry`` (an imported call, applied)."""
        from koctool.model import promotion_calls
        edit = self.context[1].get('/DATA/' + promotion_calls.ARCHIVE)
        return edit is not None and entry in edit.replacements

    def logo_number(self, logo):
        """The archive file (1-based) logo ``logo`` is read from."""
        return self.logos.numbers[logo]

    def next_entry(self):
        """The archive's next free entry (0-based): past the disc's and every file the project added."""
        replacements = self.source.replacements
        return max([len(self.source.document.entries), *(k + 1 for k in replacements),
                    *(n for n in self.records.drafts)])

    # ----------------------------------------------------------------- lookups
    @property
    def banks(self):
        """The rosters the editor lists: KOC II's stored copies follow their regular rosters (stored_copies)."""
        from koctool.model.stored_copies import HIDDEN_FILES
        return [b for b in self.records.banks if not (self.modern and b.file in HIDDEN_FILES)]

    @property
    def original(self):
        if self._original is None:
            self._original = StableRecords(original_source(self.source))
        return self._original

    def bank(self, key):
        return next(b for b in self.records.banks if b.key == key)

    def names_bank(self, names_file):
        return next(b for b in self.records.banks if b.names_file == names_file)

    def sharing(self, bank):
        """Labels of every roster that reads the same promotion-name table."""
        return [b.label for b in self.records.banks if b.names_file == bank.names_file]

    @staticmethod
    def groups(records, bank):
        result = {}
        for member in records.members(bank):
            result.setdefault(member.stable, []).append(member)
        return {stable: sorted(rows, key=lambda m: (m.slot, m.id)) for stable, rows in result.items()}

    def base_groups(self, bank):
        if bank.key not in self._base_groups:
            self._base_groups[bank.key] = {sid: tuple((m.id, m.parent) for m in rows)
                                           for sid, rows in self.groups(self.base, bank).items()}
        return self._base_groups[bank.key]

    def original_ids(self, bank):
        """{current promotion ID: its ID on the disc}; added promotions are not in it. KOC II's 引退 keeps the
        last row (StableRecords.RETIRED), so promotions added before it take the IDs from 引退's old one up and
        引退 itself is found further down."""
        try:
            return self._ids(bank, self.original.stables(bank))
        except (ValueError, IndexError):
            return {}

    def base_ids(self, bank):
        """{current promotion ID: its ID when the project was loaded}; promotions added since, and those taken out
        (REMOVED), are not in it."""
        return self._ids(bank, self.base.stables(bank), self.removed.get(bank.names_file, ()))

    def _ids(self, bank, earlier, removed=()):
        """{current ID: ID in ``earlier``} for the rows of ``earlier`` still here (``removed``: those taken out);
        added promotions sit just before KOC II's 引退, or after the last row."""
        kept = [i for i in range(len(earlier)) if i not in removed]
        current = self.records.stables(bank)
        count = len(current)
        old_retired = self.records._retired(earlier)
        new_retired = self.records._retired(current)
        if old_retired is not None and new_retired is not None and old_retired.id in kept:
            old_ids = [i for i in kept if i != old_retired.id]
            new_ids = [s.id for s in current if s.id != new_retired.id]
            mapping = dict(zip(new_ids, old_ids))
            mapping[new_retired.id] = old_retired.id
            return mapping
        return {i: kept[i] for i in range(min(count, len(kept)))}

    def base_groups_now(self, bank):
        """``base_groups`` by the promotions' current IDs (a promotion added or taken out moves the later ones)."""
        base = self.base_groups(bank)
        return {now: base[loaded] for now, loaded in self.base_ids(bank).items() if loaded in base}

    def original_stables(self, bank):
        """The disc's promotion for each current ID (None for an added one)."""
        try:
            original = self.original.stables(bank)
        except (ValueError, IndexError):
            return None
        ids = self.original_ids(bank)
        return [original[ids[i]] if i in ids else None for i in range(len(self.records.stables(bank)))]

    def original_order(self, bank):
        """The disc's promotions (their current IDs) in the disc's menu order."""
        try:
            original = self.original.stables(bank)
        except (ValueError, IndexError):
            return []
        current = {disc: now for now, disc in self.original_ids(bank).items()}
        return [current[s.id] for s in sorted(original, key=lambda s: (s.order, s.id)) if s.id in current]

    def original_groups(self, bank):
        """{current promotion ID: the disc's members ((wrestler ID, parent), ...)}."""
        if bank.key not in self._original_groups:
            try:
                groups = {sid: tuple((m.id, m.parent) for m in rows)
                          for sid, rows in self.groups(self.original, bank).items()}
            except (ValueError, IndexError):
                groups = {}
            self._original_groups[bank.key] = groups
        current = {disc: now for now, disc in self.original_ids(bank).items()}
        return {current[sid]: rows for sid, rows in self._original_groups[bank.key].items() if sid in current}

    @staticmethod
    def positions(groups):
        """{member id: (stable, slot index, parent)} from ``{stable: ((id, parent), ...)}``."""
        return {identity: (stable, index, parent) for stable, rows in groups.items()
                for index, (identity, parent) in enumerate(rows)}

    def value(self, records, key):
        kind = key[0]
        if kind == IMAGE:
            bank = getattr(records, 'logos', None) or (self.base_logos if records is self.base else self.logos)
            return records.read(bank.numbers[key[1]]) if key[1] < bank.count else None
        if kind == LOGOS:
            bank = getattr(records, 'logos', None) or logo_model.logo_bank(records.source)
            return tuple(range(bank.count))
        if kind == GROUP:
            bank = self.bank(key[1])
            return tuple((m.id, m.parent) for m in records.group(bank, key[2]))
        bank = self.names_bank(key[1])
        if kind == RETIRED:
            return records.retired_last(bank)
        if kind == REMOVED:
            return tuple(sorted(self.removed.get(key[1], ()))) if records is self.records else ()
        stables = records.stables(bank)
        if kind == ADD:
            return len(stables)
        if kind == ORDER:
            return tuple(s.id for s in sorted(stables, key=lambda s: (s.order, s.id)))
        if key[2] >= len(stables):
            return None                      # an added promotion, not in this state yet
        stable = stables[key[2]]
        return {NAME: stable.name, LOGO: stable.logo, AVAILABILITY: stable.availability}[kind]

    def original_value(self, key):
        try:
            return self.value(self.original, key)
        except (ValueError, IndexError, StopIteration):
            return None

    # ------------------------------------------------------------------ drafts
    def capture(self, drafts, keys):
        """Store the working value of ``keys`` as intents (dropped when back at the baseline)."""
        for key in keys:
            current = self.value(self.records, key)
            if current == self._baseline(key):
                drafts.pop(key, None)
            else:
                drafts[key] = current

    def _baseline(self, key):
        """``key``'s value when the session loaded, for the promotion it names now (a promotion added or taken
        out moves the later ones' IDs); the row count after the REMOVED ones for ADD."""
        kind = key[0]
        if kind == ADD:
            return len(self.base.stables(self.names_bank(key[1]))) - len(self.removed.get(key[1], ()))
        if kind in (NAME, LOGO, AVAILABILITY):
            loaded = self.base_ids(self.names_bank(key[1])).get(key[2])
            return None if loaded is None else self.value(self.base, (kind, key[1], loaded))
        return self.value(self.base, key)

    def capture_groups(self, drafts, bank):
        current = {sid: tuple((m.id, m.parent) for m in rows) for sid, rows in self.groups(self.records, bank).items()}
        base = self.base_groups_now(bank)
        for sid in set(current) | set(base):
            key = (GROUP, bank.key, sid)
            if current.get(sid, ()) == base.get(sid, ()):
                drafts.pop(key, None)
            else:
                drafts[key] = current.get(sid, ())

    def reset_working(self):
        self.records.reset()
        self.removed = {}
        # (the logos as loaded: a replayed LOGOS draft made new runs, a new executable and its bank)
        self.records.layout = {}
        self.records.__dict__.pop('logos', None)
        self.logos, self.executable = self.base_logos, self.base_executable

    # ------------------------------------------------------------------ logo drafts
    # The logo pictures themselves, edited from the Promotions page's logo chooser (the user, 2026-10-23: "Have the
    # option to import and add the promotion logos from this window. Just like how it is on the Edit Mode Parts"):
    # IMAGE / LOGOS intents like every other edit of the page (applied by Apply; one Undo each). Each helper gives
    # the page's new drafts; the page rebuilds its working state from them.
    def logo_order(self, drafts):
        """The logos now, as the session's logo indexes (None: one added since): the LOGOS draft, else them all."""
        return tuple(drafts.get((LOGOS, None), range(self.base_logos.count)))

    def loaded_picture(self, drafts, logo):
        """Logo ``logo``'s picture as the session loaded it (None for one added since)."""
        order = self.logo_order(drafts)
        loaded = order[logo] if 0 <= logo < len(order) else None
        return None if loaded is None else self.base.read(self.base_logos.numbers[loaded])

    def disc_picture(self, drafts, logo):
        """Logo ``logo``'s picture as the disc has it (None for a logo the project added)."""
        order = self.logo_order(drafts)
        loaded = order[logo] if 0 <= logo < len(order) else None
        if loaded is None or loaded > self.base_logos.retired:
            return None
        return self.original.read(self.spec.first_file + loaded)

    def logo_state(self, drafts, logo):
        """'changed' (a draft: a picture imported or restored, a logo added), 'applied' (the project's: a picture
        that is not the disc's, a logo the project added) or ''."""
        order = self.logo_order(drafts)
        if (IMAGE, logo) in drafts or (0 <= logo < len(order) and order[logo] is None):
            return 'changed'
        if logo > self.logos.retired:
            return 'applied'
        disc = self.disc_picture(drafts, logo)
        return 'applied' if disc is not None and self.records.read(self.logo_number(logo)) != disc else ''

    def with_logo_picture(self, drafts, logo, picture):
        """``drafts`` with logo ``logo``'s picture ``picture`` (texture bytes)."""
        if not 0 <= logo < self.logos.count:
            raise ValueError(f'Logo {logo + 1}: this project has {self.logos.count} logos.')
        out = dict(drafts)
        if picture == self.loaded_picture(drafts, logo):
            out.pop((IMAGE, logo), None)
        else:
            out[(IMAGE, logo)] = picture
        return out

    def with_logo_restored(self, drafts, logo):
        """``drafts`` with logo ``logo``'s picture the disc's again."""
        picture = self.disc_picture(drafts, logo)
        if picture is None:
            raise ValueError('A logo the project added has no picture on the disc: delete it instead.')
        return self.with_logo_picture(drafts, logo, picture)

    def with_logo_added(self, drafts, picture):
        """``drafts`` with a new logo after the last, its picture ``picture``: (drafts, its logo)."""
        order = self.logo_order(drafts)
        most = logo_model.most_logos(self.profile)
        if len(order) >= most:
            raise ValueError(f'This game holds {most - 1} logos to choose: this project has them all.')
        out = dict(drafts)
        out[(LOGOS, None)] = (*order, None)
        out[(IMAGE, len(order))] = picture
        return out, len(order)

    def logo_users(self, logo):
        """The promotions (name · roster) whose logo is ``logo`` now."""
        seen, users = set(), []
        for bank in self.records.banks:
            if bank.names_file in seen:
                continue
            seen.add(bank.names_file)
            users += [f'{s.name.strip() or f"Promotion {s.id:04X}"} ({bank.label})'
                      for s in self.records.stables(bank) if s.logo == logo]
        return users

    def with_logo_deleted(self, drafts, logo):
        """``drafts`` without logo ``logo`` (one the project added, no promotion's): the logos after it move up one,
        their pictures and the promotions choosing them with them."""
        order = self.logo_order(drafts)
        if not self.logos.retired < logo < len(order):
            raise ValueError('Only a logo the project added can be deleted (not one of the game\'s own).')
        users = self.logo_users(logo)
        if users:
            raise ValueError(f'{users[0]} has logo {logo + 1}: give it another logo first.')
        kept = order[:logo] + order[logo + 1:]
        out = {}
        for key, value in drafts.items():
            if key[0] == IMAGE:
                if key[1] == logo:
                    continue
                key = (IMAGE, key[1] - (key[1] > logo))
            elif key[0] == LOGO and isinstance(value, int) and value > logo:
                value -= 1
            out[key] = value
        if kept == tuple(range(self.base_logos.count)):
            out.pop((LOGOS, None), None)
        else:
            out[(LOGOS, None)] = kept
        return out

    def removable(self, bank, identity):
        """Whether promotion ``identity`` is one the project added (not on the disc, not 引退): one that can be
        taken out again."""
        stables = self.records.stables(bank)
        originals = self.original_stables(bank)
        retired = self.records._retired(stables)
        return (originals is not None and 0 <= identity < len(stables) and originals[identity] is None
                and (retired is None or identity != retired.id) and bank.scenario is None)

    def remove(self, bank, identity):
        """Take added promotion ``identity`` out of the working tables (StableRecords.remove_stable): its wrestlers
        first go back to their promotions on the disc (at the end; one with none there — a wrestler the project
        added — refuses: trade them first), the later promotions move up one ID. One the session loaded is
        remembered as REMOVED (Apply takes it out of a fresh session too)."""
        r = self.records
        if not self.removable(bank, identity):
            raise ValueError('Only a promotion the project added can be taken out (not the game\'s own, not 引退).')
        loaded = self.base_ids(bank).get(identity)
        for roster in [b for b in self.records.banks if b.names_file == bank.names_file and b.scenario is None
                       and b.file in r._rosters(bank)]:
            homes = {wrestler: home for home, rows in self.original_groups(roster).items() for wrestler, _ in rows}
            for member in r.group(roster, identity):
                home = homes.get(member.id)
                if home is None or home == identity:
                    raise ValueError(f'{member.name.strip() or f"Wrestler {member.id:04X}"} ({roster.label}) has no '
                                     'promotion on the disc: trade them to another promotion first.')
                r.move(roster, member.id, home, len([m for m in r.group(roster, home) if m.id != member.id]))
        r.remove_stable(bank, identity)
        if loaded is not None:
            self.removed.setdefault(bank.names_file, []).append(loaded)

    def recapture(self, drafts, names_file):
        """Every intent about ``names_file``'s promotions taken again from the working state, after a promotion was
        taken out (the later ones' IDs moved up): names, logos, availability, the order, the row count, the
        promotions taken out, and the members of every roster using the table."""
        for key in [k for k in drafts if k[0] in (NAME, LOGO, AVAILABILITY) and k[1] == names_file]:
            del drafts[key]
        count = len(self.records.stables(self.names_bank(names_file)))
        keys = [(kind, names_file, i) for i in range(count) for kind in (NAME, LOGO, AVAILABILITY)]
        keys += [(ADD, names_file), (REMOVED, names_file)]
        if (ORDER, names_file) in drafts:
            keys.append((ORDER, names_file))
        self.capture(drafts, keys)
        for bank in self.banks:
            if bank.names_file == names_file:
                for key in [k for k in drafts if k[0] == GROUP and k[1] == bank.key]:
                    del drafts[key]
                self.capture_groups(drafts, bank)

    # --------------------------------------------------------------- editing
    def rename(self, bank, stable, value, *, fullwidth=True):
        value = game_name(value) if fullwidth else value
        return self.records.apply(rename_stable_files(self.records.read, bank.names_file, stable, value,
                                                      self.modern, fullwidth=False))

    def availability_choices(self):
        size = _availability_layout(self.modern)[2]
        return unlock_values(self.profile, size)

    def hidden_flag(self):
        return 2 if self.modern else 0xFFFF

    def set_availability(self, bank, stable, value, *, records=None, existing=()):
        records = records or self.records
        stables = records.stables(bank)
        if not 0 <= stable < len(stables):
            raise ValueError('Choose a promotion.')
        if stables[stable].reserved:
            raise ValueError('Reserved promotion slots keep their native availability.')
        stride, offset, size = _availability_layout(self.modern)
        allowed = (stables[stable].availability, *existing)
        if not valid_flag(self.profile, value, size, existing=allowed):
            raise ValueError('Choose Available, Hidden or Unlockable with one of the game’s unlock values.')
        data = bytearray(records.read(bank.names_file))
        p = 16 + stable * stride + offset
        data[p:p + size] = value.to_bytes(size, 'little')
        return records.apply({bank.names_file: bytes(data)})

    def set_image(self, identity, data):
        return self.records.apply({self.logo_number(identity): data})

    def logo_image(self, identity):
        """Decoded (cropped) logo for the working state, cached per payload (a logo added since the load too)."""
        data = self.records.read(self.logo_number(identity))
        while len(self.logo_images) <= identity:
            self.logo_images.append(None)
        if data != self.logo_payloads.get(identity):
            self.logo_images[identity] = logo_model.decode_logo(data)
            self.logo_payloads[identity] = data
        return self.logo_images[identity]

    def logo_labels(self):
        return logo_model.logo_labels(self.records, self.logos)

    def restore_members(self, bank, stable):
        """One promotion's members back to the disc: wrestlers traded in since return to their own promotion
        (at its end), then the disc's members take their places in the disc's order. (Legacy replayed each
        member's stored slot number, which scrambles groups whose members share slot numbers.)"""
        r = self.records
        original = self.original_groups(bank)
        scenario = bank.scenario is not None
        homes = {identity: (home, parent) for home, rows in original.items() for identity, parent in rows}
        for m in r.group(bank, stable):
            home, parent = homes.get(m.id, (stable, None))
            if home != stable:
                end = len([x for x in r.group(bank, home) if x.id != m.id])
                r.move(bank, m.id, home, end, parent=parent if scenario else None)
        present = {m.id for m in r.members(bank)}
        index = 0
        for identity, parent in original.get(stable, ()):
            if identity in present:
                r.move(bank, identity, stable, index, parent=parent if scenario else None)
                index += 1


# --------------------------------------------------------------------- replay
def _describe(data, key):
    kind = key[0]
    try:
        if kind == IMAGE:
            return f'logo {key[1] + 1}'
        if kind == LOGOS:
            return 'the promotion logos'
        if kind == ORDER:
            return 'promotion order'
        if kind == ADD:
            return 'added promotions'
        if kind == REMOVED:
            return 'promotions taken out'
        if kind == RETIRED:
            return '引退 in the last row'
        if kind == CALL:
            return f'promotion call {key[1]} ({data.announcers[key[2]]})'
        if kind == CALL_AUDIO:
            return f'promotion call recording {key[1]}'
        if kind == CALL_IMPORT:
            return f'imported promotion call {key[1]} ({data.announcers[key[2]]})'
        if kind == CALL_ROUTING:
            return 'promotion announcer call routing'
        bank = data.bank(key[1]) if kind == GROUP else data.names_bank(key[1])
        name = data.records.stables(bank)[key[2]].name or f'promotion {key[2]}'
        return f'{name} ({bank.label})' if kind == GROUP else name
    except Exception:
        return str(key)


def replay(data, drafts):
    """Apply intents to ``data.records`` (fresh from the session). Raises ValueError on conflicts."""
    r = data.records
    keys = sorted(drafts, key=lambda k: (KIND_ORDER[k[0]], repr(k[1:])))
    for key in keys:
        if key[0] == LOGOS:
            _replay_logos(data, drafts[key])
    for key in keys:
        if key[0] == RETIRED and drafts[key]:
            r.repair_retired(data.names_bank(key[1]))
    for key in keys:
        if key[0] != REMOVED:
            continue
        bank = data.names_bank(key[1])
        for loaded in sorted(drafts[key], reverse=True):
            # (an ID as the session loaded it: none of the earlier taken out yet, the highest first)
            now = next((i for i, b in data.base_ids(bank).items() if b == loaded), None)
            if now is None:
                raise ValueError('The promotion table changed in another editor; take the promotion out again.')
            try:
                data.remove(bank, now)
            except ValueError as exc:
                raise ValueError(f'Taking promotion {loaded:04X} out: {exc}') from exc
    for key in keys:
        if key[0] != ADD:
            continue
        bank = data.names_bank(key[1])
        if len(r.stables(bank)) > drafts[key]:
            raise ValueError('The promotion table grew in another editor; add the promotion again.')
        while len(r.stables(bank)) < drafts[key]:
            r.add_stable(bank)
    for key in keys:
        if key[0] != NAME:
            continue
        try:
            r.apply(rename_stable_files(r.read, key[1], key[2], drafts[key], r.modern, fullwidth=False))
        except (ValueError, UnicodeError) as exc:
            raise ValueError(f'Promotion name “{drafts[key]}”: {exc}') from exc
    for key in keys:
        if key[0] != ORDER:
            continue
        bank = data.names_bank(key[1])
        target = list(drafts[key])
        current = [s.id for s in r.stables(bank)]
        if sorted(current) != sorted(target):
            raise ValueError('The promotion table changed size in another editor; reorder the promotions again.')
        for position, stable in enumerate(target):
            r.move_promotion(bank, stable, position)
    for key in keys:
        if key[0] == LOGO:
            r.set_logo(data.names_bank(key[1]), key[2], drafts[key])
        elif key[0] == AVAILABILITY:
            bank = data.names_bank(key[1])
            try:
                original = data.original.stables(bank)[key[2]].availability
            except (ValueError, IndexError):
                original = None
            data.set_availability(bank, key[2], drafts[key], records=r,
                                  existing=() if original is None else (original,))
    if (LOGOS, None) in drafts:
        _check_logos(data)
    _replay_groups(data, drafts, [k for k in keys if k[0] == GROUP])
    for key in keys:
        if key[0] == IMAGE:
            # KOC II: the logo picker draws from the logos' second set, four other screens from the third
            # (stored_copies.KOC2_LOGO_COPIES; the sets as the disc holds them: a project's may already differ);
            # with logos added, from the new runs, the disc's sets kept as the logos are (LogoBank.copies)
            bank = data.logos
            if not 0 <= key[1] < bank.count:
                raise ValueError(f'Logo {key[1] + 1}: this project has {bank.count} logos.')
            r.apply({number: drafts[key] for number in bank.files(key[1])})
    if any(key[0] in (IMAGE, LOGOS) for key in keys):
        _collage(data)
    verify(data, drafts)


def TAKEN_OUT(data):
    """The logo selector of a promotion whose logo was taken out until its LOGO draft gives it another (no logo
    has it: the field's highest value)."""
    return (1 << (8 * data.spec.size)) - 1


def _check_logos(data):
    """No promotion left on a logo taken out (after the LOGO drafts: replay)."""
    taken, seen = TAKEN_OUT(data), set()
    for bank in data.records.banks:
        if bank.names_file in seen:
            continue
        seen.add(bank.names_file)
        for stable in data.records.stables(bank):
            if stable.logo == taken:
                raise ValueError(f'{stable.name.strip() or "A promotion"} ({bank.label}) has a logo that was deleted: '
                                 'give it another logo first.')


def _replay_logos(data, wanted):
    """The logos made ``wanted`` (the indexes of the project's logos now, in their new order; None for a new
    one, its picture an IMAGE draft): the game's own stay first. More than the game's: KOC II two runs of the
    added logos (``logo_picker``: all logos as single files, then as one group; made for the most the picker
    holds, so that no file moves as logos come and go; the group counts the logos); Red / Green one run of the
    added ones (``legacy_logos``: the game's own are read where they are), and the executable naming them; the
    game's own count: its own code back (the runs stay, unread). A logo taken out moves the promotions after it
    down one; one a promotion has cannot be taken out."""
    from koctool.model import legacy_logos, logo_picker
    r = data.records
    old = data.logos
    wanted = tuple(wanted)
    own = old.retired + 1
    modern = data.profile == logo_model.KOC2
    most = logo_model.most_logos(data.profile)
    if len(wanted) < own or wanted[:own] != tuple(range(own)):
        raise ValueError(f'The game\'s own {own} logos stay as they are.')
    if len(wanted) > most:
        raise ValueError(f'This game holds {most} logos (the Retired marker counted).')
    if wanted == tuple(range(old.count)):
        return
    fits = (logo_picker.expected(data.original_executable) if modern
            else legacy_logos.expected(data.original_executable, data.profile))
    if data.executable is None or not fits:
        raise ValueError('This executable is not laid out as the game\'s own: logos cannot be added to it.')
    kept = {logo for logo in wanted if logo is not None}
    new_index = {logo: n for n, logo in enumerate(wanted) if logo is not None}
    # (a promotion on a logo taken out is marked TAKEN_OUT: its own LOGO draft, replayed after, gives it another;
    # one still marked then refuses — _check_logos)
    taken = TAKEN_OUT(data)
    for logo in range(old.count):
        if logo not in kept:
            new_index[logo] = taken
    payloads = [r.read(old.numbers[logo]) if logo is not None else None for logo in wanted]
    count = len(wanted)
    runs = old.runs
    if runs is None and count > own:
        first = data.next_entry()
        runs = (first, first + logo_picker.MOST) if modern else (first, None)
    if runs is not None and modern:
        singles, group = runs
        files = {}
        for i in range(logo_picker.MOST):
            payload = (payloads[i] if payloads[i] is not None else payloads[0]) if i < count else b''
            files[singles + 1 + i] = payload
            files[group + 1 + i] = payload
            r.layout[singles + 1 + i] = (1, f'file{singles + i:04X}.tm2')
            r.layout[group + 1 + i] = (count if i == 0 and count > own else 1, f'file{group + i:04X}.tm2')
        r.apply(files)
    elif runs is not None:                          # (Red / Green: the added logos alone, one run)
        singles = runs[0]
        files = {}
        for i in range(most - own):
            logo = own + i
            payload = (payloads[logo] if payloads[logo] is not None else payloads[0]) if logo < count else b''
            files[singles + 1 + i] = payload
            r.layout[singles + 1 + i] = (1, f'file{singles + i:04X}.tm2')
        r.apply(files)
    seen = set()
    for bank in r.banks:                            # (the promotions after a logo taken out: one down)
        if bank.names_file in seen:
            continue
        seen.add(bank.names_file)
        for index, stable in enumerate(r.stables(bank)):
            moved = new_index.get(stable.logo, stable.logo)
            if moved != stable.logo:
                data_ = bytearray(r.read(bank.names_file))
                spec = data.spec
                p = 16 + index * spec.stride + spec.offset
                data_[p:p + spec.size] = moved.to_bytes(spec.size, 'little')
                r.apply({bank.names_file: bytes(data_)})
    if modern:
        exe = logo_picker.applied(data.executable, data.original_executable, count, *(runs or (None, None)))
    else:
        exe = legacy_logos.applied(data.executable, data.original_executable, data.profile, count,
                                   runs[0] if runs else None)
    data.executable = exe
    from types import SimpleNamespace
    data.logos = logo_model.logo_bank(SimpleNamespace(profile=data.profile, executable=exe,
                                                      original_document=data.source.original_document))
    r.logos = data.logos


def _collage(data):
    """KOC II: the logo picker's collage of small logos (promotion_logos.COLLAGE) drawn again for the logos as
    the project now has them (the user, 2026-10-18: "When Promotion Logos are updated, ensure for KOC2 the
    texture ... is updated accordingly too"): each logo that is not the disc's in its cells, the others as the
    disc has them."""
    from koctool.archive.file_types import decoded_entry
    entry = logo_model.COLLAGE.get(data.profile)
    if entry is None:
        return
    r, source = data.records, data.source
    original = bytes(decoded_entry(source.original_document, entry))
    changed = {}
    for logo in set(logo_model.COLLAGE_CELLS.values()):
        number = data.spec.first_file + logo
        now = bytes(r.read(data.logos.numbers[logo]))
        if now != bytes(decoded_entry(source.original_document, number - 1)):
            changed[logo] = logo_model.decode_logo(now, crop=False)
    template = bytes(r.read(entry + 1))
    new = logo_model.updated_collage(template, original, changed)
    if new != template:
        r.apply({entry + 1: new})


def _replay_groups(data, drafts, keys):
    r = data.records
    by_bank = {}
    for key in keys:
        by_bank.setdefault(key[1], []).append(key)
    for bank_key, group_keys in by_bank.items():
        bank = data.bank(bank_key)
        scenario = bank.scenario is not None
        # 1) bring every drafted member into its target group (at the end)
        for key in group_keys:
            stable = key[2]
            for identity, parent in drafts[key]:
                members = {m.id: m for m in r.members(bank)}
                member = members.get(identity)
                if member is None:
                    raise ValueError(f'{_describe(data, key)}: wrestler {identity:04X} no longer exists in this roster.')
                if member.stable == stable and (not scenario or member.parent == parent):
                    continue
                end = len([m for m in r.group(bank, stable) if m.id != identity])
                position = end
                if member.stable == stable:
                    position = next(i for i, m in enumerate(r.group(bank, stable)) if m.id == identity)
                try:
                    r.move(bank, identity, stable, position, parent=parent if scenario else None)
                except ValueError as exc:
                    raise ValueError(f'{_describe(data, key)}: {exc}') from exc
        # 2) order each group: drafted members first, anything another editor added after them
        for key in group_keys:
            stable = key[2]
            wanted = [identity for identity, _ in drafts[key]]
            parents = dict(drafts[key])
            current = [m.id for m in r.group(bank, stable)]
            desired = wanted + [identity for identity in current if identity not in parents]
            for index, identity in enumerate(desired):
                group = r.group(bank, stable)
                if index < len(group) and group[index].id == identity:
                    continue
                try:
                    # Members another editor added keep their own parent (None = unchanged).
                    r.move(bank, identity, stable, index, parent=parents.get(identity) if scenario else None)
                except ValueError as exc:
                    raise ValueError(f'{_describe(data, key)}: {exc}') from exc


def verify(data, drafts):
    r = data.records
    for key, wanted in drafts.items():
        if key[0] in (CALL, CALL_AUDIO, CALL_IMPORT, CALL_ROUTING):
            continue                        # (staged into the executable and KC2FIRE.AFS by ``stage``)
        if key[0] == GROUP:
            have = [(m.id, m.parent) for m in r.group(data.bank(key[1]), key[2])]
            ids = {identity for identity, _ in wanted}
            if [row for row in have if row[0] in ids] != list(wanted):
                raise ValueError(f'{_describe(data, key)}: member order could not be applied; '
                                 'the roster changed in another editor.')
        elif key[0] == ORDER:
            if data.value(r, key) != tuple(wanted):
                raise ValueError('The promotion order could not be applied.')
        elif key[0] == LOGOS:
            if data.logos.count != len(wanted):
                raise ValueError('The promotion logos could not be added or taken out.')
        elif data.value(r, key) != wanted:
            raise ValueError(f'{_describe(data, key)}: the value could not be applied.')


def stage(data, drafts):
    """(archive_edits, replaced_files) for ``drafts`` applied to a fresh ``data``."""
    from koctool.projects.project_replacements import ArchiveEdit
    before = data.executable
    replay(data, drafts)
    r = data.records
    calls = {key: value for key, value in drafts.items() if key[0] == CALL}
    audio = {key[1]: value for key, value in drafts.items() if key[0] == CALL_AUDIO}
    imports = {(key[1], key[2]): value for key, value in drafts.items() if key[0] == CALL_IMPORT}
    archive = None
    from koctool.model import promotion_calls
    patched = data.calls is not None and promotion_calls.is_all_modes(data.executable)
    regular = data.names_bank(2001) if data.calls is not None else None
    routing = patched and promotion_calls.routing_repairs(data.executable,
        len(r.stables(regular)),data.retired_id(r))
    repair_order = None
    if patched and drafts.get((RETIRED, 2001)):
        base_stables = data.base.stables(regular)
        retired = data.base._retired(base_stables)
        if retired is not None and retired.id != len(base_stables) - 1:
            repair_order = [s.id for s in base_stables if s.id != retired.id] + [retired.id]
    gone = sorted(data.removed.get(2001, ()), reverse=True) if regular is not None else []
    kept = len(data.base.stables(regular)) - len(gone) if regular is not None else 0
    added = len(r.stables(regular)) - kept if regular is not None else 0
    if calls or audio or imports or repair_order or routing or drafts.get((CALL_ROUTING,2001)) or (patched and (added > 0 or gone)):
        if data.calls is None:
            raise ValueError('This game\'s promotion calls are not where KOC II keeps them: they cannot be changed.')
        exe = data.executable
        if repair_order:
            exe = promotion_calls.reordered(exe, repair_order)
        if patched:
            # (promotions taken out take their rows with them, the later ones moving up; promotions added now take
            # 引退's ID one after another, 引退 moving down: their calls follow them)
            repair_mapping = {old: new for new, old in enumerate(repair_order or ())}
            for at in sorted((repair_mapping.get(old, old) for old in gone), reverse=True):
                if promotion_calls.FIRST_HIGH_ROW <= at < promotion_calls.CAPACITY:
                    exe = promotion_calls.removed(exe, at)
            old = kept - 1
            for n in range(max(0, added)):
                exe = promotion_calls.inserted(exe, old + n)
        if not promotion_calls.is_all_modes(exe) and (any(key[1] >= promotion_calls.ROWS for key in calls) or
                                                       any(row >= promotion_calls.ROWS for row, _ in imports)):
            # (a call for a promotion past ID 18: the game's calls made to cover every promotion, in every mode;
            # the user, 2026-10-22: "All modes", "Put it where it should be")
            exe = promotion_calls.all_modes(exe, retired=data.retired_id(r))
        for (_, row, announcer), entry in sorted(calls.items()):
            if (row, announcer) not in imports:
                exe = promotion_calls.with_call(exe, row, announcer, entry)
        if audio or imports:
            now = promotion_calls.table(exe)
            path, edit, plan, assigned = promotion_calls.stage_archive(
                *data.context, audio, {key: (adx, now[key[0]][key[1]]) for key, adx in imports.items()})
            for (row, announcer), entry in assigned.items():
                exe = promotion_calls.with_call(exe, row, announcer, entry)
            if assigned:
                exe = promotion_calls.with_stream_limit(exe, max(assigned.values()))
            archive = (path, edit, plan)
        if promotion_calls.is_all_modes(exe) and not any(any(row) for row in
                                                        promotion_calls.table(exe)[promotion_calls.FIRST_HIGH_ROW:]):
            exe = promotion_calls.stock(exe, data.original_executable)  # (no added promotion has a call: the game's own)
        # (each promotion its own call; the same call one company, no call when they meet — the disc's own table the
        # disc's own sharing)
        exe = promotion_calls.grouped(exe)
        exe = promotion_calls.repair_routing(exe,len(r.stables(regular)),data.retired_id(r))
        data.executable = exe
    exe_changed = data.executable is not None and data.executable != before
    if not r.dirty and not exe_changed and archive is None:
        return {}, {}
    source = data.source
    edits, files = {}, {}
    if archive is not None:                         # (KC2FIRE.AFS: imported calls, recordings given back)
        path, edit, plan = archive
        edits[path], files[path] = edit, plan
    if r.dirty or r.layout:
        changes, plan = r.stage()
        edits[source.iso_key] = ArchiveEdit(source.document, changes, source.game, None, source.baseline)
        files[source.iso_key] = plan
    if exe_changed:                                 # (KOC II: the logo picker for the logos, logo_picker)
        from koctool.projects.file_replacement import FileReplacement
        files[data.executable_key] = FileReplacement(data.executable)
    return edits, files
