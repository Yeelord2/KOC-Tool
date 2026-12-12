"""Find editable Shift-JIS fields while retaining the surrounding binary layout."""
import re
import struct

_RUN = re.compile(rb'(?:[\x20-\x7e\xa1-\xdf]|[\x81-\x9f\xe0-\xfc][\x40-\x7e\x80-\xfc])+')


def _readable(raw):
    try:
        text = raw.decode('cp932')
    except UnicodeDecodeError:
        return None
    if any(not (c.isprintable() or c in '\r\n\t\u3000') or 0xe000<=ord(c)<=0xf8ff for c in text):
        return None
    return text


def _halfwidth_kana(c):
    return 0xff61 <= ord(c) <= 0xff9f


def _noise(text):
    """Binary data that happens to decode: half-width kana mixed with kanji or ASCII letters/digits."""
    if not any(_halfwidth_kana(c) for c in text):
        return False
    return any(0x4e00 <= ord(c) <= 0x9fff or (c.isascii() and c.isalnum()) for c in text)


def _aligned_start(data, start, end):
    """Drop 1-3 leading single-byte characters that belong to the previous binary record.

    Fixed-size records often end in a value whose last byte is printable (for
    example 0x270F = 9999 ends in 0x27, an apostrophe). When the text that
    follows starts on a 4-byte boundary just after it, the field starts there.
    """
    if start == 0 or data[start - 1] == 0 or start % 4 == 0:
        return start
    for skip in (1, 2, 3):
        position = start + skip
        if position >= end or position % 4:
            continue
        prefix = data[start:position]
        lead = data[position]
        if all(0x20 <= b <= 0x7e or 0xa1 <= b <= 0xdf for b in prefix) and (0x81 <= lead <= 0x9f or 0xe0 <= lead <= 0xfc):
            return position
        break
    return start


def mixed_text(data, *, force=False):
    if not 16<=len(data)<=16*1024*1024:
        return None
    headered = struct.unpack_from('<I',data)[0]==len(data)-16 and not any(data[4:16])
    # The move-category table has 28-byte names and four uint16 attributes.
    # Every record must validate before exposing its full text capacity.
    if headered and (len(data)-16)%36==0:
        fields=[];names=0
        for start in range(16,len(data),36):
            raw=data[start:start+28];end=raw.find(0)
            if end<0 or any(raw[end:]) or _readable(raw[:end]) is None:
                break
            fields.append((start,27))
            names += any(c.isalpha() for c in raw[:end].decode('cp932'))
        else:
            if len(fields)>=2 and names>=2:
                return dict(structure='embedded',encoding='cp932',fields=[list(f) for f in fields],record_size=36,
                            text_data_start=16,text_data_end=len(data))
    fields=[];strong=0;coverage=0
    cluster_start=cluster_end=cluster_bytes=cluster_strong=0
    text_cluster=False
    for match in _RUN.finditer(data):
        start,end=match.span()
        if end==len(data) or data[end]!=0 or not 4<=end-start<=2048:
            continue
        start=_aligned_start(data,start,end)
        text=_readable(data[start:end])
        if text is None or _noise(text):
            continue
        kana=sum(0x3040<=ord(c)<=0x30ff for c in text)
        kanji=sum(0x4e00<=ord(c)<=0x9fff for c in text)
        latin=sum(c.isascii() and c.isalpha() for c in text)
        letters={c.lower() for c in text if c.isascii() and c.isalpha()}
        if not (kana+kanji>=2 or latin>=4 and len(letters)>=3 and latin*2>=len(text)):
            continue
        fields.append((start,end-start))
        # IEEE floats can decode into plausible kanji/half-width mixtures.
        # Require kana-rich prose or varied ASCII words as file-level evidence;
        # short kanji names remain available inside an established text table.
        halfwidth = any(0xff61<=ord(c)<=0xff9f for c in text)
        convincing = (kana>=2 and not halfwidth and (kana+kanji)*2>=len(text) or
                      text.isascii() and latin>=6 and len(letters)>=4 and latin*3>=len(text)*2
                      and re.search(r'[a-z]{4}|[A-Z]{4}',text) is not None)
        strong += convincing
        coverage += end-start
        if start-cluster_end>256:
            cluster_start=start;cluster_bytes=cluster_strong=0
        cluster_end=end;cluster_bytes+=end-start;cluster_strong+=convincing
        text_cluster |= cluster_strong>=4 and cluster_bytes>=max(1,end-cluster_start)*.12
    if not fields:
        return None
    if not force and not (strong>=2 and (text_cluster or
            strong>=len(fields)*.3 and (headered or coverage>=len(data)*.08))):
        return None
    return dict(structure='embedded',encoding='cp932',fields=[list(f) for f in fields],
                text_data_start=0,text_data_end=len(data))
