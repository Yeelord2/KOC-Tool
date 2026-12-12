"""The developers' files left in KOC II's KC2FIRE.000 that the game never loads (no loader call or table refers to
them), read-only:

  2029  move / action spreadsheet: TSV, CR LF, 3,591 rows × 19 columns. Certain: row id (1-3636, with gaps), motion
        code (ST-P000, XRA090 …), name (game text). Best readings of the rest: a group number (0-330), the id - 1,
        start posture class (0-3) and state id, end posture class and state id, a 0-8 value, two columns always 100
        or 0, six link ids, a 0-3 value.
  2030  voice script: a line per KC2FIRE.AFS clip, ``<clip>＿<what is said>[＿<note>]``. A voice clip is its file's
        name without its zeros (ks0006.adx = ks6, a0550b.adx = a550b); the music files are named as they are, in
        capitals (K06 = k06.adx, not the commentary clip k6 = k0006.adx). NOT in the AFS's order for every family
        (km, oc, on and a few kc / nc / fc are stored in another order): matched to files by name, never by line.
  2031  C header of the AFS: ``#define KS0006_ADX (5974) /* ks0006.adx */`` for its 9,003 files.
Joined by name they say what every sound is.
"""
import re

MOVES, SCRIPT, HEADER = 2029, 2030, 2031      # (0-based KC2FIRE.000 entries; EditText.read takes them + 1)
DEFINE = re.compile(r'#define\s+(\w+)\s+\((\d+)\)\s*/\*\s*(\S+)\s*\*/')
# (the readings of 2029's columns: (title, hover))
MOVE_COLUMNS = (('ID', 'Row id'), ('Motion', 'Motion code'), ('Group', 'A group number (0-330)'),
                ('Name', 'The move or action\'s name'), ('5', 'The id - 1'),
                ('6', 'Start posture class (0-3)'), ('7', 'Start state id'), ('8', 'End posture class (0-3)'),
                ('9', 'End state id'), ('10', 'A value 0-8'), ('11', 'Always 100 or 0'), ('12', 'Always 100 or 0'),
                ('13', 'A link id'), ('14', 'A link id'), ('15', 'A link id'), ('16', 'A link id'),
                ('17', 'A link id'), ('18', 'A link id'), ('19', 'A value 0-3'))


def moves(data):
    """[cells] of the spreadsheet's rows."""
    return [line.split('\t') for line in bytes(data).decode('cp932').split('\r\n') if line.strip()]


def clip_key(name):
    """('ks', 6, '') for 'ks0006.adx' / 'ks6', ('a', 550, 'b') for 'a0550b.adx' / 'a550b', else None."""
    m = re.fullmatch(r'([A-Za-z]+?)(\d+)([A-Za-z]?)(?:\.adx)?', name.strip(), re.IGNORECASE)
    return (m.group(1).lower(), int(m.group(2)), m.group(3).lower()) if m else None


def script(data):
    """[(clip, what is said, note)] of the voice script's lines that name a clip."""
    out = []
    for line in bytes(data).decode('cp932', 'replace').split('\r\n'):
        if not line.strip():
            continue
        parts = line.split('＿')
        if parts[-1].strip().upper() == 'ADX' or len(parts) == 1:
            # (a file named as its header define is, nothing said: 'K06＿2＿ADX' is k06_2.adx, '#define VS356＿ADX'
            # vs356.adx; a bare 'K06' is k06.adx)
            stem = '_'.join(p.strip() for p in (parts[:-1] if len(parts) > 1 else parts))
            out.append((stem.split()[-1] if stem.strip() else '', '', ''))
            continue
        clip = parts[0].split()[-1] if parts[0].strip() else ''
        if clip:
            out.append((clip, parts[1], '＿'.join(parts[2:])))
    return [row for row in out if row[0]]


def header(data):
    """{AFS entry: file name} of the C header."""
    return {int(m.group(2)): m.group(3) for m in DEFINE.finditer(bytes(data).decode('cp932', 'replace'))}


def clip_entries(names):
    """(exact, padded): AFS entries by their file's name ('k06'), and by the voice clips' (family, number, letter) of
    the zero-padded names (three digits or more: k0006 → ('k', 6, '')). Each a list: 345 names are on more than
    one entry (gn0247.adx, kn0001.adx …)."""
    exact, padded = {}, {}
    for entry, name in sorted(names.items()):
        stem = name.lower().rsplit('.', 1)[0]
        exact.setdefault(stem, []).append(entry)
        m = re.fullmatch(r'([a-z]+?)(\d{3,})([a-z]?)', stem)
        if m:
            padded.setdefault((m.group(1), int(m.group(2)), m.group(3)), []).append(entry)
    return exact, padded


def entries_of(clip, exact, padded):
    """The AFS entries a script clip is: its file by name (the music's capitals: K06 = k06.adx), else the voice
    clip's zero-padded file (k6 = k0006.adx); [] for a clip the disc has no file of."""
    entries = exact.get(clip.lower())
    if entries is None:
        key = clip_key(clip)
        entries = padded.get(key, []) if key else []
    return entries


def sounds(script_data, header_data):
    """[(AFS entry, file name, clip, what is said, note)] of every AFS file, in the AFS's order."""
    names = header(header_data)
    exact, padded = clip_entries(names)
    said = {}
    for clip, text, note in script(script_data):
        for entry in entries_of(clip, exact, padded):
            if entry not in said or not said[entry][1]:
                said[entry] = (clip, text, note)
    return [(entry, names[entry], *said.get(entry, ('', '', ''))) for entry in sorted(names)]
