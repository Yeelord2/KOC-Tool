"""KOCTool.ini settings shared by every interface: default discs, recent projects and preferences."""
import configparser
import os
from pathlib import Path

from koctool.iso.inventory_reader import GAMES, IsoImage
from koctool.paths import APP_DIR

# KOCTOOL_CONFIG lets tests and portable setups use another settings file.
CONFIG_FILE = os.environ.get('KOCTOOL_CONFIG') or str(APP_DIR / 'KOCTool.ini')
MAX_RECENT = 8


def read_config(path=CONFIG_FILE):
    config = configparser.ConfigParser(interpolation=None)
    path = Path(path)
    if path.exists():
        raw = path.read_bytes()
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = raw.decode('cp1252')
        config.read_string(text)
    return config


def write_config(config, path=CONFIG_FILE):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8') as output:
        config.write(output)
    temporary.replace(path)


def load_default_isos(path=CONFIG_FILE):
    config = read_config(path)
    return {serial: config.get('DefaultISOs', serial, fallback='') for serial in GAMES}


def validate_iso(path, serial):
    with IsoImage(path) as iso:
        if iso.serial != serial:
            raise ValueError(f'Select the {GAMES[serial][1]} disc. This file is {iso.title}.')
        return iso.path


def identify_iso(path):
    """Return (serial, title) for a supported disc, or raise ValueError."""
    with IsoImage(path) as iso:
        return iso.serial, iso.title


# The games' own executables as their discs hold them (SHA-1): a disc with another one has been changed (a
# translation, a disc this tool or another built).
STOCK_EXECUTABLES = {'SLPM_656.02': '4909a6480b545c982bcae9be8936619722919f80',
                     'SLPM_652.06': '79bca265f22689a86f83e3c5134ec94ab7ae0ab2',
                     'SLPM_651.76': 'b919fcbc303086577724ec090fb80bb12a6424d1'}


def is_stock_iso(path):
    """Whether a disc image is a game's own, unchanged disc (its executable the game's own); False when it
    cannot be read."""
    import hashlib
    try:
        with IsoImage(path) as iso:
            entry = next(e for e in iso.entries if e.name == iso.serial)
            return hashlib.sha1(iso.read_entry(entry)).hexdigest() == STOCK_EXECUTABLES.get(iso.serial)
    except Exception:
        return False


def save_default_isos(path, values):
    # Validate the entire proposal before modifying any setting.
    values = {serial: validate_iso(value, serial) if value.strip() else ''
              for serial, value in values.items() if serial in GAMES}
    config = read_config(path)
    config['DefaultISOs'] = values
    write_config(config, path)


def import_sources(profile):
    """The same source preference in every game-to-game import view."""
    preferred = {'SLPM_656.02': 'SLPM_652.06', 'SLPM_652.06': 'SLPM_656.02'}.get(profile)
    return tuple(sorted(GAMES, key=lambda serial: (serial == profile, serial != preferred)))


def initial_import_source(profile, paths):
    return next((serial for serial in import_sources(profile) if paths.get(serial)), profile)


def recent_projects(path=CONFIG_FILE):
    config = read_config(path)
    value = config.get('RecentProjects', 'projects', fallback='')
    return [p for p in value.split('|') if p and Path(p).exists()][:MAX_RECENT]


def remember_project(project, path=CONFIG_FILE):
    project = str(Path(project))
    items = [p for p in recent_projects(path) if Path(p) != Path(project)]
    items.insert(0, project)
    _store_recent(items[:MAX_RECENT], path)
    return items[:MAX_RECENT]


def forget_project(project, path=CONFIG_FILE):
    items = [p for p in recent_projects(path) if Path(p) != Path(project)]
    _store_recent(items, path)
    return items


def clear_recent(path=CONFIG_FILE):
    _store_recent([], path)


def _store_recent(items, path):
    config = read_config(path)
    if 'RecentProjects' not in config:
        config['RecentProjects'] = {}
    config['RecentProjects']['projects'] = '|'.join(items)
    write_config(config, path)


def preference(name, default='', path=CONFIG_FILE):
    return read_config(path).get('Interface', name, fallback=default)


def set_preference(name, value, path=CONFIG_FILE):
    config = read_config(path)
    if 'Interface' not in config:
        config['Interface'] = {}
    config['Interface'][name] = str(value)
    write_config(config, path)
