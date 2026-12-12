"""Text-entry preference for the currently open project; never bulk conversion."""
WIDTHS=('full','half')
_width='full'
_HALF={code:code-0xFEE0 for code in range(0xFF01,0xFF5F)}
_HALF.update({0x3000:32,0x2019:39,0x201D:34})


def set_width(value):
    global _width
    if value not in WIDTHS:raise ValueError('Unknown text width.')
    _width=value


def get_width():return _width


def normalize(value):
    from koctool.model.edit_text import _FULLWIDTH_NAME
    return value.translate(_HALF if _width=='half' else _FULLWIDTH_NAME)
