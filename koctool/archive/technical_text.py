"""Recognise printable machine data without rejecting game dialogue/labels."""
import re


def technical_text(text):
    """Return a format/description only for a positively identified structure.

    Comments alone are not a signature: the scenario dialogue uses them too.
    Full-width numeric menu choices also remain editable game text.
    """
    content = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    content = re.sub(r'(?m)^\s*//[^\r\n]*', '', content).strip('\ufeff\0 \r\n\t')
    if re.search(r'\bACWDATA\s+\w+\s*\[', content) and re.search(r'\b_i(?:Augment|Mode|MaxNumber)\b', content):
        return 'camera-script', 'Camera/animation control data'
    if re.search(r'(?m)^\s*#define\s+\w+\s+\(?\d+', content):
        return 'source-header', 'Asset ID definitions'
    if re.search(r'(?m)^BOOT2\s*=\s*cdrom', content) or re.match(r'PS2X\s+[\s\S]*?\btitle0\s*=', content):
        return 'configuration', 'PS2 system configuration'
    lines = [line.strip() for line in content.replace('\0', '\n').splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    # Native matrices contain only ASCII numbers/punctuation or repeated flags.
    # Do not normalise full-width digits: those also occur in menu option lists.
    if all(re.fullmatch(r'[0-9eE+.,;\-\s]+', line) and re.search(r'[0-9]', line) for line in lines):
        return 'numeric-table', 'Numeric game data'
    if len(lines) >= 4 and all(re.fullmatch(r'[○×\s]+', line) for line in lines):
        return 'flag-table', 'Game flag table'
    if len(lines) >= 4 and all(re.fullmatch(r'[ABCD]+(?:\s+[ABCD]+)+', line) for line in lines):
        return 'rank-table', 'Game rank table'
    if len(lines) >= 4 and all(re.fullmatch(r'Ａ[０-９]{4}\s+[０-９]+', line) for line in lines):
        return 'asset-id-table', 'Asset ID table'
    return None
