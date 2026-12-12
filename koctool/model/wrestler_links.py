"""Physical roster identities; mode descriptors remain separately selectable.

The normal roster uses IDs 0..154 in files 2000/2003/2005. Sample descriptor
IDs in file2006 are permuted in the combined databases. This permutation was
verified against all 157 complete native sample records (excluding roster ID),
not inferred from display names. The permutation is retained for audits only:
matching records alone are not aliases. KOC2 gameplay-field sharing is handled
separately by wrestler_mode_data, following initialization beyond the loaders.
"""

II_SAMPLE_ROSTERS = (
    276,277,278,279,280,281,282,283,284,285,286,287,288,289,290,291,292,293,294,295,
    296,297,298,299,300,301,206,205,207,214,198,223,183,215,157,195,196,216,224,225,
    217,222,185,187,186,188,219,218,221,220,165,190,213,226,272,184,168,169,197,267,
    268,158,202,189,275,212,156,167,204,176,177,178,191,231,232,192,166,194,261,193,
    235,233,234,237,238,244,265,264,241,242,243,236,239,240,245,246,179,273,271,269,
    270,248,247,263,182,181,180,208,302,159,303,230,227,228,229,304,203,305,173,209,
    262,249,308,309,266,251,252,210,307,211,175,253,174,161,254,259,200,201,257,160,
    164,162,163,199,170,171,172,255,256,258,306,250,260,274,155,
)
_SAMPLE_IDS = {stored:sample for sample,stored in enumerate(II_SAMPLE_ROSTERS)}

# All fifteen native record arrays match, including both profiles/move/logic
# banks and all four appearances. Other same-name scenario records differ.
LEGACY_IDENTICAL_ROSTERS=(83,84,87,89,92,93,94,95)


def link_legacy_records(rows,profile):
    return independent_records(rows)


def link_records(rows):
    return independent_records(rows)


def independent_records(rows):
    """Keep the existing lookup API without hiding or synchronizing any bank."""
    return {row.key:(row,) for row in rows},list(rows)
