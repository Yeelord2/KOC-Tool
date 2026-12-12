# King of Colosseum Tool — Qt interface conventions

The Qt UI (`koctool/qt`) sits on the shared game layers (`koctool/model`, `codecs`,
`archive`, `iso`, `projects`). The legacy tkinter UI (`koctool/viewers`, `koctool/ui`,
`koctool/app.py`) stays runnable until every page reaches parity — do not change it
unless a fix belongs in shared code.

## Building blocks

| Module | Purpose |
|---|---|
| `session.py` | `ProjectSession`: project state with the legacy `MainApp` attribute names (`current_iso_path`, `iso_reader`, `replaced_files`, `archive_edits`, `archive_comment_db`, `text_width`, `_mark_unsaved()`, …). Signals: `opened`, `closed`, `dirty_changed`, `assets_changed(source)`. `serial`, `is_koc2`, `game_title`. |
| `main_window.py` | Sidebar, page stack, Save / Build, `run_busy` (modal overlay), `show_task` (status-bar progress), `toast`, `error`, `ask`, `show_page(page_id, **kwargs)`. |
| `pages/__init__.py` | `Page` base class and the `SPECS` registry (sidebar order, icons, game gating). |
| `pages/editor_base.py` | `EditorPage`: background load, local drafts, Apply / Revert, rebasing apply. **Every editor page derives from it.** |
| `tasks.py` | `run_task(work(context), done, failed, progress, finished)` — thread pool; callbacks on the UI thread. `context.progress(msg, pct)`, `context.cancelled` (Event), `context.check()`. |
| `widgets.py` | `label(text, role)`, `button(text, icon, variant)`, `tool_button`, `Card`, `IconBadge`, `SearchField`, `EmptyState`, `PageHeader`, `hbox/vbox`, `human_size`, `set_role`. |
| `theme.py` | Tokens: `theme.tokens().accent`, `.changed`, `.applied`, `.hidden`, `.danger`, … Never hard-code colours. |
| `icons.py` | `icons.icon(name)`; names in `icons.names()`. |
| `modelview.py` | `ModelView` (OpenGL): `set_scene(scene, binding)`, `set_frame_geometry(geometry)`, `set_hidden(indices)`, `set_option(...)`, `reset_camera()`; `ModelPanel.toolbar(view)` for the standard controls. |
| `audio.py` | `AudioTransport` widget (`load(pcm, rate, info)`, `unload()`), `PCMPlayer`, `stop_all()`, `waveform_peaks`. One audible stream at a time across the app. Decode with `koctool.codecs.audio_preview.decode_audio_bytes(data, fmt)`. |
| `imageview.py` | `ImageView` (`set_image(qimage, source_pil)`, `fit()`, `actual_size()`, `pixel_hovered` signal), `pil_to_qimage`, `display_image(pil, ps2_alpha=, ignore_alpha=)`. |
| `koctool/model/texture_binding.py` | `bind(scene, pictures)` / `bind_automatic(scene, find_candidate_result)` → `TextureBinding` for `ModelView`. |

## Editor pages (`EditorPage`)

```python
class SurvivalPage(EditorPage):
    games = ('SLPM_656.02',)
    def build(self, body): ...                 # create widgets once
    def load(self, context):                   # worker thread
        return SurvivalRecords.open(context.iso, context.edits, context.files, progress=context.progress)
    def populate(self, records): ...           # UI thread, fill widgets from records
    def pending(self): return dict(self.drafts)   # {} when clean
    def stage(self, records, drafts):          # worker (or UI) thread
        for key, value in drafts.items(): records.set(key, value)
        return records.stage()                 # -> (archive_edits, replaced_files)
    def discard(self): self.drafts.clear()
```

* Text still being typed in an editor must become a draft before applying: override
  `commit_editors()` (return False to stop the apply, e.g. invalid text) — it runs before
  `apply()`, `apply_pending()` and `apply_async(callback)`. Save and Build use `apply_async`
  on every page with pending drafts, one page at a time, behind the overlay.
* Theme-dependent custom painting: `theme.follow(self, callback)` (the connection is owned by
  the widget and dies with it). Never connect `theme.signals.changed` to a lambda capturing
  `self` — a deleted widget would be called on the next theme switch.
* Keep drafts as **field-level changes** (e.g. `{(record_id, field): value}`) so `stage`
  can re-apply them to a freshly loaded model — this is the rebase that lets several
  editors apply in any order. Never compare whole-archive tokens to refuse an apply.
* Call `self.changed()` after every draft edit (enables Apply/Revert, marks the sidebar dot).
* Highlight edited rows/fields with `tokens().changed` (draft) — applied values are simply the
  new baseline after reload.
* Validation errors: raise `ValueError` from `stage` (shown with drafts kept) or show inline
  using `label(..., 'error')`. Ask before destructive operations with `self.window.ask(...)`.
* Long operations inside a page (imports, previews) use `run_task`; show progress with
  `self.window.show_task(msg, pct)` / `show_task(None)`. Use `self.window.run_busy` only when
  the whole project must wait (rare).
* No new top-level windows. Small modal `QDialog`s are fine for focused tasks (add wrestler,
  import options, confirmations). Everything else lives inside the page: tabs
  (`QTabWidget`), splitters, side panels.
* Lists of records: search field on top (`SearchField`), `QTreeView`/`QTableView` with a model
  for anything above a few hundred rows; detail form on the right.
* Tables never scroll sideways: `fit_columns(view, natural=None)` (widgets.py) keeps columns within the
  view; `enable_row_hover(view)` highlights whole rows (custom delegates derive from `HoverRowDelegate`).
  Pages' tables get both automatically when the page is created; build dialogs' tables with them.
* Viewers: viewport first, controls under it, descriptive text last in a fixed-height block
  (`preview.fixed_lines`). Use `preview.ModelStage` for any 3D view (parts overlay, transport for
  animations only, reset camera) and `preview.PicturePanel` for textures.
* Add a widget to its layout (or give it a parent) **before** `show()` / `setVisible(True)` /
  `setHidden(False)`: a parentless widget that is shown opens as its own little window for a moment.
* Buttons made with `button()` (and `ask()` buttons) colour themselves from their text: Create / Add /
  New → green, Delete / Remove → the normal button colour, red (text, border, trash icon) only under the
  pointer (`widgets.apply_intent`, `set_icon`'s hover tint; never colour a delete button or trash icon red
  yourself — a menu action's trash: `icons.icon('trash', None, active=t.delete_hover)`). Selection, focus and primary actions
  use the blue accent. Game colours: `theme.game_colour(serial)` / `label(text, theme.game_role(serial))`.
* Headers (page, card and dialog titles, tabs, group boxes, table columns, message-box titles) use
  Title Case; minor words (a, an, the, and, or, of, to, in, on, for, at, by, with, from) stay lower
  case unless first. Body text, buttons and field labels use sentence case.
* Don't give repeated widgets (rows, cells, chips) their own `setStyleSheet`: Qt re-processes every
  widget style sheet on a theme switch. Paint the state in `paintEvent` from `theme.tokens()` (see
  `FieldRow`, `StateCell`, `modes_common.HighlightRow`) or use a dynamic property and a rule in theme.py.
* Game artwork in the UI (Moves tab badges, the 魂 button, the 攻撃属性 box) comes from
  `pages/move_badges.py`: colours are sampled from the project's textures, Japanese text gets an English
  tooltip.
* Every game's captions are read from its caption textures (`model/game_captions.py`: KOC II `GROUPS`,
  Red / Green `LEGACY_GROUPS` with one box per caption on their shared sheets; recogniser in
  `codecs/label_ocr.py`, cached under `%LOCALAPPDATA%\KOCTool\label-cache`). Pages ask
  `pages/game_labels.py` (`caption`, `appearance_caption`, `tab`, `option`, `category`, `attack_type`,
  `moves_screen`, `screen`, `name_caption` …); it answers for the open game (`set_captions(groups, serial)`)
  with the original game's captions until the project's are read. Hover text is the direct English
  (`model/caption_english.py`: add new Japanese strings there).
* The Wrestlers page builds one of two layouts: KOC II's tabs, or Red / Green's (their edit menu:
  `NameEntryTab`, `LegacySkillTab`, `LegacyLogicTab`, and the shared Appearance / Parameters / Moves tabs in
  their Red / Green look). The tabs are rebuilt when a project of the other kind opens. Add a caption by adding its texture region and slots to `game_captions.GROUPS` (and,
  for a new texture, its stock SHA-1 to `game_captions.STOCK`); a caption the game writes from a text table
  instead of a picture goes in `game_captions.TEXT_GROUPS` (entry, the strings before it). Changed captions
  are read both ways: Japanese by `label_ocr`, Latin (a translated disc) by `codecs/latin_ocr.py` with the
  vocabulary from `game_captions.vocabulary` (add a text file there if a translation's words live in it).
* Drop-downs (`OptionCombo`) show the English of Japanese options on hover by themselves: game data
  values come from `model/english_names.json` (moves, parts, entrance items, voices, profile / skill
  values), captions from `caption_english.TRANSLATIONS`. A page that sets a box's tooltip should keep
  `combo.current_tip()` in it.
* 3D playback: use `modelview.PoseCache` (pose each whole frame once, blend between) and pace by the
  view's `frameSwapped`; never pose a clip from a plain timer on every tick.

## Cross-page navigation (other pages)

* `window.show_page('hex', data=bytes, name=str, readonly=bool, offset=int, on_apply=callable)`
* `window.show_page('textures', data=bytes, name=str)` — decoded and shown in the Texture Viewer.
* `window.show_page('models', data=bytes, name=str)` / `(scene=dict, binding=TextureBinding, name=str)`
* `window.show_page('media', data=bytes, name=str)` — audio/video playback.
* `window.show_page('wrestlers', wrestler=identity)`, `('promotions', promotion=identity)`,
  `('referees', referee=index)`, `('survival', path=n)`, `('match_rules', mode=name)` — select a record.

## Testing

* Test scripts must set `KOCTOOL_CONFIG` to a scratch copy of `KOCTool.ini` before importing
  `koctool`; otherwise saving a project or a page preference writes into the user's settings.
* Offscreen rendering: `QT_QPA_PLATFORM=offscreen`, `QT_QPA_FONTDIR=C:\Windows\Fonts`, and
  `QFontDatabase.addApplicationFont('C:/Windows/Fonts/msgothic.ttc')` (the offscreen platform does
  not load `.ttc` collections, so kanji would render as boxes). OpenGL needs a real window: create
  it, move it off-screen and use `grabFramebuffer()`.
* Use the real ISOs read-only; never write next to them. Model-layer checks live in
  `pancrase_checks/verify_*.py`.
* Unhandled exceptions in slots are logged to `%LOCALAPPDATA%\KOCTool\errors.log` and shown as a
  toast (see `qt/app.py`); don't rely on that — guard slots that call into the model.
