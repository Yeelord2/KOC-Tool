"""Archive IDs at the UI boundary; existing entry/comment keys stay one-based."""

DATABASE_HEADER = "File ID (hex, zero-based)=File Type;Comments;Table 1 Length;Table 2 Length\n"


def format_file_id(index):
    """Display a one-based ArchiveFile index as a zero-based hexadecimal ID."""
    return f"{index - 1:04X}"


def parse_file_id(value):
    """Convert a displayed hexadecimal ID back to the internal entry key."""
    return int(str(value), 16) + 1


def database_uses_hex_ids(lines):
    """Unmarked databases retain their historical one-based decimal keys."""
    return any(line.startswith('File ID (hex, zero-based)=') for line in lines)
