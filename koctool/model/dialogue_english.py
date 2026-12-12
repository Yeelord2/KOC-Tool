"""The English of KOC II's Match Maker dialogue (its 1,529 pages: briefings, verdicts, advice, tips) and the Dojo's
761 lines, for their hovers on the Text page (the user, 2026-10-22: "Add the English hover for the Match Maker
dialogue", "Also add English hover for the Dojo dialogue"). dialogue_english.json maps each page's / line's words
as the disc has them (model.mm_dialogue.words, model.dojo.line_text) to their English; a page someone has rewritten
has none until it is the disc's again. One English for each recurring term and name across all of it (the names as
english_names.json gives them).
"""
import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _table():
    try:
        return json.loads(Path(__file__).with_name('dialogue_english.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def english(text):
    """The English of a dialogue page's or line's words (as the disc has them), or None."""
    if not text:
        return None
    table = _table()
    found = table.get(text)
    if found is None:
        plain = text.replace('\r\n', '\n')
        found = table.get(plain) or table.get(plain.rstrip()) or table.get(plain.strip())
    return found
