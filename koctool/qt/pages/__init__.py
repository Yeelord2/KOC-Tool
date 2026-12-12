"""Workspace pages and the registry that builds the sidebar."""
from dataclasses import dataclass
from importlib import import_module

from PyQt6.QtWidgets import QWidget


class Page(QWidget):
    """Base class for every workspace page.

    Editor pages keep drafts locally and stage them into the project session in
    ``apply_pending`` (the legacy "flush to memory"). The window calls it before
    saving or building so no edit is ever silently dropped.
    """
    page_id = ''
    title = ''
    subtitle = ''

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.session = window.session
        self.stale = True

    # Lifecycle ---------------------------------------------------------------
    def on_show(self, **kwargs):
        """Called every time the page becomes visible. Reload here when ``stale``."""

    def on_hide(self):
        pass

    def on_project_opened(self):
        self.stale = True

    def on_project_closed(self):
        self.stale = True

    def on_assets_changed(self, source):
        if source is not self and not self.has_pending():
            self.stale = True

    def shutdown(self):
        """Release threads, audio and GPU resources before the page is destroyed."""

    # Editor protocol -----------------------------------------------------------
    def has_pending(self):
        return False

    def apply_pending(self):
        return True

    def discard_pending(self):
        pass

    def header_subtitle(self):
        return self.subtitle

    # Helpers -------------------------------------------------------------------
    def status(self, message):
        self.window.set_status(message, page=self)      # (this page's own line: not shown on another page)

    def toast(self, message, kind='info'):
        self.window.toast(message, kind)


@dataclass(frozen=True)
class PageSpec:
    page_id: str
    title: str
    icon: str
    group: str
    target: str                 # 'module:Class'
    subtitle: str = ''
    requires_project: bool = True
    games: tuple | None = None  # supported serials; None means every game
    shortcut: str = ''

    def load(self):
        module, _, name = self.target.partition(':')
        return getattr(import_module(module), name)

    def supports(self, serial):
        return self.games is None or serial in self.games


KOC2_ONLY = ('SLPM_656.02',)
LEGACY_ONLY = ('SLPM_651.76', 'SLPM_652.06')
P = 'koctool.qt.pages.'

SPECS = (
    PageSpec('home', 'Home', 'home', '', P + 'home:HomePage', 'Projects, games and quick actions', requires_project=False),
    PageSpec('files', 'Files', 'folder', 'Project', P + 'files:FilesPage', 'Browse the disc, archives and entries'),
    PageSpec('changes', 'Changes & Build', 'hammer', 'Project', P + 'changes:ChangesPage', 'Everything that will be written to the output ISO'),
    PageSpec('wrestlers', 'Wrestlers', 'users', 'Roster', P + 'wrestlers:WrestlersPage', 'Profiles, moves, logic, appearance and availability'),
    PageSpec('promotions', 'Promotions', 'flag', 'Roster', P + 'promotions:PromotionsPage', 'Promotions, stables, members and logos'),
    PageSpec('referees', 'Referees', 'whistle', 'Roster', P + 'referees:RefereesPage', 'Referee appearance, parameters and availability'),
    PageSpec('arenas', 'Arenas', 'map', 'Roster', P + 'arenas:ArenasPage', 'Ring designs and venues: names, menu pictures, parts and availability'),
    PageSpec('edit_mode', 'Edit Mode Parts', 'shirt', 'Roster', P + 'edit_mode:EditModePage', 'Create-a-wrestler parts, colours and slots'),
    PageSpec('match_rules', 'Match Rules', 'scale', 'Game Modes', P + 'match_rules:MatchRulesPage', 'Rule sets and Match Maker options', games=KOC2_ONLY),
    PageSpec('title_matches', 'Title Matches', 'trophy', 'Game Modes', P + 'title_matches:TitleMatchesPage', 'Championships and title-match settings', games=KOC2_ONLY),
    PageSpec('survival', 'Survival', 'route', 'Game Modes', P + 'survival:SurvivalPage', 'Survival roads, opponents and rules', games=KOC2_ONLY),
    PageSpec('match_maker', 'Match Maker', 'grid', 'Game Modes', P + 'match_maker:MatchMakerPage', 'Scenarios, shows, quotas, titles and attendance', games=KOC2_ONLY),
    PageSpec('trial_road', 'Trial Road', 'map', 'Game Modes', P + 'trial_road:TrialRoadPage', 'Weekly schedules, venues, titles and staff per route', games=LEGACY_ONLY),
    PageSpec('text', 'Game Text', 'type', 'Content', P + 'text:TextPage', 'Menus, modes, text files and option text with half/full width entry'),
    PageSpec('unlocks', 'Unlocks & Hidden', 'unlock', 'Content', P + 'unlocks:UnlocksPage', 'Unlock rules and restored hidden content (e.g. Pancrase)'),
    PageSpec('porter', 'KOC Porter', 'transfer', 'Tools', P + 'porter:PorterPage', 'Port parts, animations and sounds between the three games'),
    PageSpec('afs_importer', 'AFS Importer', 'archive', 'Tools', P + 'afs_importer:AfsImporterPage',
             'Import sounds from an AFS or replace a complete audio archive', games=KOC2_ONLY),
    PageSpec('converters', 'Converters', 'repeat', 'Tools', P + 'converters:ConvertersPage', 'Model, image, audio, animation, video and compression', requires_project=False),
    PageSpec('hex', 'Hex Editor', 'binary', 'Tools', P + 'hex:HexPage', 'Inspect and patch any file or archive entry', requires_project=False),
    PageSpec('textures', 'Texture Viewer', 'image', 'Tools', P + 'textures:TexturePage', 'TM2, PIW and palette textures', requires_project=False),
    PageSpec('models', 'Model & Animation', 'cube', 'Tools', P + 'models:ModelPage', 'MDL models, animations and poses', requires_project=False),
    PageSpec('media', 'Media Player', 'music', 'Tools', P + 'media:MediaPage', 'ADX, VAG, ADPCM and PSS playback', requires_project=False),
    PageSpec('settings', 'Settings', 'settings', '', P + 'settings:SettingsPage', 'Appearance and default discs', requires_project=False),
)

BY_ID = {spec.page_id: spec for spec in SPECS}
