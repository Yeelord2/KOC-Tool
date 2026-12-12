"""KOC II rule styles, Survival / Match Maker / Title Match rule sets and title links."""
from PyQt6.QtWidgets import QTabWidget, QVBoxLayout

from koctool.model.match_rules_records import MODES, MatchRulesRecords
from koctool.qt.pages import KOC2_ONLY
from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.modes_common import BusyBodyMixin, note, on_theme
from koctool.qt.pages.modes_rules import RulesetPanel, TitleLinksPanel, rules_drafts, rules_rebase
from koctool.qt.widgets import button

TABS = (*MODES, 'Title Links')
TAB_NOTES = {
    MODES[0]: 'Exhibition rule styles are the defaults Configuration applies when a style is chosen. '
              '“Keep current value” leaves that rule as the player last set it. Availability controls whether a '
              'style can be picked; Pancrase (0002) also follows the Restore switch in Unlocks & Hidden.',
    MODES[1]: 'Survival rule files hold five 30-rule sets per path (Singles, Tag, fallback and finals). Path-specific '
              'rules are also editable in Survival → Rules.',
    MODES[2]: 'Match Maker show and title rules per scenario. Option flags choose which values Match Maker offers for '
              'each rule.',
    MODES[3]: 'Title Match presets (archive file 1448) and the final overrides applied when a title match starts. '
              'Duplicate a preset to give one championship its own rules, then link it in Title Links.',
    'Title Links': '',
}


class MatchRulesPage(BusyBodyMixin, EditorPage):
    games = KOC2_ONLY
    unsupported_text = 'Match rules use the King of Colosseum II rule format.'

    def build(self, body):
        self._pending_mode = None
        self._dirty = set()
        self.undo_button = button('Undo', 'undo', variant='ghost', clicked=self.undo, tooltip='Undo the last rule edit')
        self.toolbar_left.addWidget(self.undo_button)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.tabs = QTabWidget()
        self.panels = []
        for name in TABS:
            panel = TitleLinksPanel(self) if name == 'Title Links' else RulesetPanel(self, name)
            if TAB_NOTES.get(name):
                panel.layout().insertWidget(0, note(TAB_NOTES[name], 'faint'))
            self.panels.append(panel)
            self.tabs.addTab(panel, name)
        self.tabs.currentChanged.connect(self._tab_changed)
        layout.addWidget(self.tabs)
        on_theme(body, lambda: self.model is not None and self.refresh_view())

    # ------------------------------------------------------------ host API
    def rules(self):
        return self.model

    def rules_action(self, fn):
        if self.busy or self.model is None:
            return
        try:
            fn()
        except (ValueError, IndexError, KeyError, StopIteration) as exc:
            self.window.toast(str(exc) or 'This rule cannot be changed.', 'warning')
        self.refresh_view()
        self.changed()

    # ----------------------------------------------------------- lifecycle
    def on_show(self, mode=None, **kwargs):
        if mode:
            self._pending_mode = mode
        super().on_show(**kwargs)
        self._select_pending()

    def _select_pending(self):
        if self._pending_mode and self.model is not None:
            if self._pending_mode in TABS:
                self.tabs.setCurrentIndex(TABS.index(self._pending_mode))
            self._pending_mode = None

    def load(self, context):
        return MatchRulesRecords.open(context.iso, context.edits, context.files, progress=context.progress)

    def populate(self, model):
        self._dirty = set(range(len(self.panels)))
        self.refresh_view()
        self._select_pending()

    def refresh_view(self):
        current = self.tabs.currentIndex()
        self._dirty.update(range(len(self.panels)))
        self._refresh_panel(current)
        self._tab_titles()
        self.undo_button.setEnabled(bool(self.model is not None and self.model.history) and not self.busy)

    def _refresh_panel(self, index):
        if self.model is not None and index in self._dirty:
            self._dirty.discard(index)
            self.panels[index].refresh()

    def _tab_changed(self, index):
        self._refresh_panel(index)

    def _tab_titles(self):
        r = self.model
        if r is None:
            return
        changed = {k[0] for k, v in r.cells.items() if v != r.saved.get(k)}
        modes = {e.mode for e in r.sets if e.key in changed}
        links = 'links' in changed
        for i, name in enumerate(TABS):
            dirty = links if name == 'Title Links' else name in modes
            self.tabs.setTabText(i, f'{name}  •' if dirty else name)

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, 'undo_button'):
            self.undo_button.setEnabled(bool(self.model is not None and self.model.history) and not self.busy)

    # -------------------------------------------------------------- drafts
    def pending(self):
        return rules_drafts(self.model)

    def stage(self, model, drafts):
        return rules_rebase(model, drafts).stage(model)

    def discard(self):
        if self.model is not None:
            self.model.reset()

    def undo(self):
        if self.model is not None and self.model.history:
            self.model.undo()
            self.refresh_view()
            self.changed()
