# King of Colosseum Tool (v5)

A modding tool for the PlayStation 2 *King of Colosseum* games:

| Game | Serial |
|---|---|
| King of Colosseum (Red) – Shin Nippon × Zen Nippon × Pancrase Disc | SLPM_651.76 |
| King of Colosseum (Green) – NOAH × Zero-One Disc | SLPM_652.06 |
| King of Colosseum II | SLPM_656.02 |

## Getting started on Windows

1. Download **KOC-Tool-v5.zip** from [Releases](https://github.com/Yeelord2/KOC-Tool/releases/tag/v5) and extract the entire folder to a writable location.
2. Run **First Time Setup.cmd** and select **python.exe** from a 64-bit Python 3.12 installation. The setup window links to Python.org if you need it.
3. Once the tool opens, choose your own supported disc image under **Settings → Default Discs**. Game discs and personal mod projects are separate from this download.
4. For future launches, use **Start KOC Tool.cmd**.

Setup needs internet access the first time. It installs and checks the required packages inside the tool’s own `.venv` folder.

## Running from source

If you prefer to run it directly from an environment with the requirements installed:

```
python KOCTool.py                     # new single-window interface (PyQt6)
python KOCTool.py path\to\mod.kocproj # open a project directly
```

Requirements: Python 3.12, PyQt6, numpy, Pillow, PyOpenGL, sounddevice, PyAV (`av`).
`koctool/codecs/_native_codec.dll` accelerates compression and ADPCM 100–300×; the
Converters page warns if it cannot be loaded.

## The workspace

Everything lives in one window. The sidebar groups the pages; the top bar always shows
the project, **Save** (Ctrl+S) and **Build ISO** (Ctrl+B). **Ctrl+K** opens a command palette.
Editors keep your edits as drafts (a dot appears next to the page in the sidebar) until you
press **Apply changes** — Save and Build apply every page's drafts automatically, and pages
merge their changes with whatever other pages applied in the meantime.

| Page | What it does |
|---|---|
| Home | Start a project in one click per game (default discs), recent projects, project dashboard |
| Files | Disc tree, archive entries (search, type filter, comments database), live preview of textures, models (auto-textured), animations, audio, video, text; replace (with automatic conversion), reset, hex-edit, extract |
| Changes & Build | Everything the next build writes; revert individual files; output ISO; free-space and DVD-size checks |
| Wrestlers · Edit Mode Parts · Promotions · Referees | Roster editors (profiles, moves, logic, appearance, parts, slots, logos, availability) |
| Match Rules · Title Matches · Survival · Match Maker (KOC II) | Mode editors |
| Trial Road (Red/Green) | Weekly schedules per route: match types, titles, venues, rings, staff, show names |
| Game Text | Menus, modes and text files, with a Full ／ Half width switch per editor |
| Unlocks & Hidden | Unlock rules and restored hidden content (e.g. Pancrase) |
| KOC Porter | Port wrestlers, parts, sounds, moves and animations between the three games |
| Converters | Images/TM2, models (MDL/OBJ/FBX), audio (WAV/MP3/ADX/VAG/ADPCM), animations, PSS video, LZSS compression — batch, verified |
| Hex Editor | Insert/overwrite, size lock, undo/redo, find/replace with `??` wildcards and either-width text, Shift-JIS column, data inspector, bookmarks, apply straight back to an archive entry |
| Texture Viewer · Model & Animation · Media Player | Stand-alone viewers for files, folders and archives |
| Settings | Dark/light theme, default discs |

The source disc is never modified: builds always go to a separate output ISO.

## Sharing wrestlers

Open **Wrestlers** and choose a wrestler. Select **More → Export wrestler** to save a
`.kocedit` file with all attires, profile data, appearance, skills, parameters, moves,
signature and finisher tags, COM logic and referenced parts and sounds.

Use **More → Import wrestler** in another project for the same game edition. Choose
a new roster entry and promotion, or replace a selected wrestler. Replacing preserves
the destination slot, promotion, order, availability and extra attire slots. Save the
project to keep your import. Use **KOC Porter** for transfers between editions.

Matching parts and recordings are reused across attires even if the slots have
different names or numbers. Select **Only use existing parts and sounds** to cancel
the whole import if it would need any new asset slots.

## Projects

`.kocproj` files and their `.assets` folders are unchanged and remain compatible with the
classic interface (new saves add an optional `game_serial` key, which the classic UI ignores).

Two per-user caches under `%LOCALAPPDATA%\KOCTool` make projects and pages open faster; both can
be deleted at any time:

* `replacement-cache` — compressed replacements; always decoded and compared with the saved asset
  before use.
* `catalog-cache` — archive entry identification; keyed by the archive bytes and the identification
  code, and checked against the archive table on load.

`KOCTool.ini` holds default discs, recent projects and interface preferences. Set the
`KOCTOOL_CONFIG` environment variable to use another settings file (portable setups, tests).
Unexpected errors are logged to `%LOCALAPPDATA%\KOCTool\errors.log`.

## Notes for modders

* **Memory-card saves.** Changing the roster (adding, importing or deleting wrestlers or attires)
  or expanding created-wrestler slots changes the save layout. The editors warn before such
  changes; KOC II saves can be converted onto a changed roster.
* **Red/Green deletions** are limited to the most recently added wrestler, because created
  wrestler IDs follow the normal roster.
* **Relocation is safe.** All three games open files by name (no hard-coded disc sectors), so
  files that grow are moved and the ISO9660/UDF records updated.

## Development

* `koctool/qt/CONVENTIONS.md` — how pages are built (EditorPage, tasks, theme tokens, widgets).
* `koctool/model`, `codecs`, `archive`, `iso`, `projects` — game logic shared by both interfaces.
* Keep private project files, disc images, saved corrections and settings outside commits.
