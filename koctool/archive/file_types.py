"""Content-based asset identification and validated KOC text tables."""

from dataclasses import dataclass
import codecs
import io
import struct
from koctool.archive.technical_text import technical_text

from koctool.codecs.LZSS import decompress_comp


@dataclass(frozen=True)
class AssetType:
    extension: str
    family: str
    format: str = ""
    description: str = ""
    text: dict | None = None


UNKNOWN = AssetType(".bin", "binary", description="Unknown binary")
RASTER_FORMATS = {"PNG": ".png", "JPEG": ".jpg", "BMP": ".bmp", "TGA": ".tga",
                  "TIFF": ".tiff", "GIF": ".gif", "WEBP": ".webp", "ICO": ".ico"}


def parse_text(data, alignment=128):
    if len(data) < 16:
        raise ValueError("Text table header is truncated.")
    count1, count2, length, reserved = struct.unpack_from("<4I", data)
    if count1 and count2 == length == reserved == 0:
        if count1 == len(data) - 16:
            try:
                text = data[16:].decode("cp932")
                if text and all(c.isprintable() or c in "\r\n\t\u3000" for c in text):
                    return {"structure": "headered", "encoding": "cp932",
                            "text_data_start": 16, "text_data_end": len(data)}
            except UnicodeDecodeError:
                pass
        if (len(data) - 16) % count1 == 0:
            stride = (len(data) - 16) // count1
            if stride in (40, 48):
                try:
                    slots = [data[p:p + stride] for p in range(16, len(data), stride)]
                    names = [slot[:slot.index(0)].decode("cp932") for slot in slots]
                    if (sum(bool(name) for name in names) >= min(2, count1)
                            and all(all(c.isprintable() or c in "\r\n\t\u3000" for c in name) for name in names)):
                        return {"structure": "records", "encoding": "cp932", "entry_size": stride,
                                "table1_count": count1, "text_data_start": 16, "text_data_end": len(data)}
                except (ValueError, UnicodeDecodeError):
                    pass
    if count1 and count2 == 2 and length == 16 and 16 < reserved <= len(data) and (reserved - 16) % count1 == 0:
        stride = (reserved - 16) // count1
        if stride in (16, 32, 64, 128, 256):
            try:
                values = [data[i:i + stride] for i in range(16, reserved, stride)]
                decoded = [v[:v.index(0)].decode("cp932") for v in values]
                if (any(decoded) and all(not any(v[v.index(0):]) for v in values)
                        and all(all(c.isprintable() or c in "\r\n\t\u3000" for c in s) for s in decoded)):
                    return {"structure": "fixed", "entry_size": stride, "table1_count": count1,
                            "text_data_start": 16, "text_data_end": reserved, "encoding": "cp932"}
            except (ValueError, UnicodeDecodeError):
                pass
    table_end = 16 + count1 * 8
    if not count2 or not length or table_end > len(data) or reserved != 0:
        raise ValueError("Not a supported KOC text table.")
    candidates = []
    for name, stride in (("A", 12), ("B", 32), ("C", 4)):
        start = table_end + count2 * stride
        end = start + length
        if end > len(data) or len(data) - end > alignment or any(data[end:]):
            continue
        block = data[start:end]
        if not block or block[-1] != 0:
            continue
        boundaries = {0}
        boundaries.update(i + 1 for i, value in enumerate(block[:-1]) if value == 0)
        offsets = [struct.unpack_from("<I", data, table_end + i * stride)[0] for i in range(count2)]
        if any(offset not in boundaries and offset != 0xFFFFFFFF for offset in offsets):
            continue
        try:
            strings = [s.decode("cp932") for s in block.split(b"\0") if s]
        except UnicodeDecodeError:
            continue
        if not strings or any(any(ord(c) < 32 and c not in "\r\n\t" for c in s) for s in strings):
            continue
        candidates.append({"structure": name, "entry_size": stride, "table1_count": count1,
                           "table2_count": count2, "text_data_length": length, "table1_end": table_end,
                           "text_data_start": start, "text_data_end": end, "file_size": len(data),
                           "matched_plus_one": len(data) == end + 1, "encoding": "cp932",
                           "alignment": alignment if len(data) > end and len(data) % alignment == 0 else 1})
    if len(candidates) != 1:
        raise ValueError("Unsupported or ambiguous KOC text table.")
    return candidates[0]


def text_strings(data, info, *, errors="strict"):
    if info['structure']=='embedded':
        result=[]
        for start,capacity in info['fields']:
            raw=data[start:start+capacity+1].split(b'\0',1)[0]
            try:text=raw.decode(info['encoding']);decode_error=None
            except UnicodeDecodeError as exc:
                if errors=='strict':raise
                text=raw.decode(info['encoding'],errors=errors);decode_error=str(exc)
            result.append(dict(index=len(result),offset=start,length=len(raw),text=text,
                               bytes=raw,capacity=capacity,decode_error=decode_error))
        return result
    if info["structure"] in ("plain", "nul", "headered"):
        offset = info.get("text_data_start", 0) + len(info.get("bom", b""))
        # (a pool may end before the file's padding: its trailing NULs are no entries)
        text = data[offset:info.get("text_data_end") if info["structure"] == "nul" else None].decode(info["encoding"])
        records = text.splitlines(keepends=True) if info["structure"] != "nul" else [s + "\0" for s in text.split("\0")[:-1]]
        result = []
        for record in records:
            ending = next((v for v in ("\r\n", "\n", "\r") if record.endswith(v)), "") if info["structure"] != "nul" else "\0"
            value = record[:-len(ending)] if ending else record
            raw = data[offset:offset + len(value.encode(info["encoding"]))]
            if raw.decode(info["encoding"]) != value:
                raise ValueError("Unsupported text encoding boundary.")
            separator = ending.encode(info["encoding"])
            result.append({"index": len(result), "offset": offset, "length": len(raw), "text": value,
                           "bytes": raw, "ending": separator})
            offset += len(raw) + len(separator)
        return result
    if info["structure"] in ("fixed", "records"):
        result = []
        for i, start in enumerate(range(info["text_data_start"], info["text_data_end"], info["entry_size"])):
            value = data[start:start + info["entry_size"]].split(b"\0", 1)[0]
            result.append({"index": i, "offset": start, "length": len(value), "text": value.decode(info["encoding"]), "bytes": value})
        return result
    result = []
    start, end = info["text_data_start"], info["text_data_end"]
    while start < end:
        stop = data.index(b"\0", start, end)
        if stop > start:
            result.append({"index": len(result), "offset": start, "length": stop - start,
                           "text": data[start:stop].decode(info["encoding"]), "bytes": data[start:stop]})
        start = stop + 1
    return result


def rebuild_text(data, info, changes):
    strings = text_strings(data, info, errors='backslashreplace' if info['structure']=='embedded' else 'strict')
    if info['structure']=='embedded':
        output=bytearray(data)
        for item in strings:
            value=changes.get(item['index'],item['text'])
            if value==item['text']:
                continue
            raw=value.encode(info['encoding'],errors='strict')
            if b'\0' in raw or len(raw)>item['capacity']:
                raise ValueError(f"Text entry {item['index']+1} must fit in {item['capacity']} Shift-JIS bytes.")
            start=item['offset'];size=item['capacity']+1
            output[start:start+size]=raw.ljust(size,b'\0')
        return bytes(output)
    if info["structure"] in ("plain", "nul", "headered"):
        output = bytearray(data[:info.get("text_data_start", 0)] + info.get("bom", b""))
        for item in strings:
            value = changes.get(item["index"], item["text"])
            if "\0" in value:
                raise ValueError("An individual text entry cannot contain a NUL separator.")
            raw = item["bytes"] if value == item["text"] else value.encode(info["encoding"], errors="strict")
            # Headerless pools may be referenced by offsets in another file.
            if info["structure"] == "nul" and len(raw) != item["length"]:
                raise ValueError(f"Text entry {item['index'] + 1} must encode to exactly {item['length']} bytes. "
                                 "This text pool has no local pointer table; resizing could break external references.")
            if info["structure"] == "headered" and (len(raw) != item["length"] or len(value) != len(item["text"])):
                raise ValueError(f"Text entry {item['index'] + 1} must keep its original byte and character counts. "
                                 "Character-list indexing has not been verified for resizing.")
            output.extend(raw)
            output.extend(item["ending"])
        if info["structure"] == "nul" and info.get("text_data_end") is not None:
            output.extend(data[info["text_data_end"]:])         # (the padding after the pool, as it was)
        return bytes(output)
    if info["structure"] in ("fixed", "records"):
        output = bytearray(data)
        for item in strings:
            text = changes.get(item["index"], item["text"])
            value = item["bytes"] if text == item["text"] else text.encode(info["encoding"], errors="strict")
            capacity = item["length"] + 1 if info["structure"] == "records" else info["entry_size"]
            if b"\0" in value or len(value) >= capacity:
                raise ValueError(f"Text entry {item['index'] + 1} must fit in {capacity - 1} encoded bytes.")
            output[item["offset"]:item["offset"] + capacity] = value.ljust(capacity, b"\0")
        return bytes(output)
    start, end = info["text_data_start"], info["text_data_end"]
    edits = {s["offset"] - start: changes[s["index"]].encode(info["encoding"], errors="strict")
             for s in strings if s["index"] in changes and changes[s["index"]] != s["text"]}
    result, positions, cursor = bytearray(), {}, 0
    for value in data[start:end].split(b"\0")[:-1]:
        positions[cursor] = len(result)
        updated = edits.get(cursor, value)
        if b"\0" in updated:
            raise ValueError("A text entry cannot contain a NUL character.")
        result.extend(updated + b"\0")
        cursor += len(value) + 1
    output = bytearray(data[:start])
    for i in range(info["table2_count"]):
        offset = info["table1_end"] + i * info["entry_size"]
        old = struct.unpack_from("<I", output, offset)[0]
        if old != 0xFFFFFFFF:
            struct.pack_into("<I", output, offset, positions[old])
    struct.pack_into("<I", output, 8, len(result))
    output.extend(result)
    if info["alignment"] > 1:
        output.extend(bytes((-len(output)) % info["alignment"]))
    else:
        output.extend(data[end:])
    parse_text(bytes(output), info["alignment"] if info["alignment"] > 1 else 128)
    return bytes(output)


def _model_header(data, size):
    if len(data) < 0x94:
        return None
    length, tag = struct.unpack_from("<I", data)[0], struct.unpack_from("<I", data, 0x50)[0]
    if length < 0x70 or length % 16 or length > size or tag != 0x60000000 | ((length - 0x70) // 16):
        return None
    pos = 0x58
    while pos + 4 <= len(data) and data[pos:pos + 4] == bytes(4):
        pos += 4
    if pos + 0x38 > len(data) or struct.unpack_from("<I", data, pos)[0] != 0x6C038000:
        return None
    command = struct.unpack_from("<I", data, pos + 0x34)[0]
    count = struct.unpack_from("<I", data, pos + 0x24)[0] & 0x7FFF
    units = {0x6C: 4, 0x6D: 3}.get(command >> 24)
    if not units or command & 0xFFFF != 0x8003 or not count or count * units != (command >> 16) & 255:
        return None
    return "koc1" if units == 4 else "koc2"


def _text_prefix(head):
    encodings = ("utf-16",) if head.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp932")
    for encoding in encodings:
        try:
            text = codecs.getincrementaldecoder(encoding)().decode(head, final=False)
        except UnicodeDecodeError:
            continue
        if (any(c != "\0" for c in text)
                and all(c.isprintable() or c in "\0\r\n\t\u3000" for c in text)):
            return True
    return False


def detect_asset(data, *, compressed=False, allocated_size=None, alignment=128):
    """Identify headers first, then validate candidate texture chains and text tables."""
    data = bytes(data)
    size = allocated_size or len(data)
    try:
        head = decompress_comp(data, min(256, size)) if compressed else data[:min(256, size)]
    except ValueError:
        return UNKNOWN
    if model := _model_header(head, size):
        return AssetType(".mdl", "model", model, "KOC Red/Green model" if model == "koc1" else "KOC2 model")
    if len(head) >= 0x70 and head[:4] == b'\x70\0\0\0' and head[0x50:0x54] == b'\0\0\0\x60':
        try:
            from koctool.codecs.koc_assets import parse_model
            full = decompress_comp(data) if compressed else data[:size]
            parsed = parse_model(full)
            return AssetType('.mdl', 'model', parsed.format, 'KOC model with empty parts')
        except ValueError:
            pass
    from koctool.model.draw_models import is_draw_header, parse_draw_stream
    if is_draw_header(head):
        try:
            full = decompress_comp(data) if compressed else data[:size]
            packets = parse_draw_stream(full)
            if packets:
                encoding = packets[0].encoding
                game = "KOC2" if encoding == "int16" else "KOC Red/Green"
                return AssetType(".mdl", "model", "draw-" + encoding, game + " DMA/VIF geometry")
            return AssetType(".bin", "binary", "empty-draw", "Empty DMA drawing stream")
        except ValueError:
            pass
    if head.startswith(b"TIM2") and len(head) >= 128 and head[4:6] in (b"\x04\x01", b"\x03\x00", b"\x04\x00") and struct.unpack_from("<H", head, 6)[0]:
        return AssetType(".tm2", "texture", "koc2", "TIM2 texture")
    if len(head) >= 16:
        b0, b1, b2, b3, a, psize, mode, tex0, w, h = struct.unpack_from("<4B6H", head)
        if ((b0 & 15, psize, mode) in ((0, 8, 2), (1, 16, 16))
                and 1 <= b0 >> 4 <= 10 and 1 <= b1 & 15 <= 10 and b2 == 0 and b3 in (0, 128)):
            try:
                from koctool.codecs.koc_assets import parse_texture
                full = decompress_comp(data) if compressed else data[:size]
                if len(full) > size:
                    raise ValueError("Texture exceeds its declared allocation.")
                parsed = parse_texture(full)
                depths = "/".join(str(n) for n in sorted({p.bits_per_pixel for p in parsed.pictures}))
                return AssetType(".tm2", "texture", "koc1", f"Red/Green {depths}-bit texture")
            except ValueError:
                pass
    if head.startswith(b"IECS") and head[16:24] == b"IECSuqeS":
        return AssetType(".seq", "soundbank", "sequence", "Sony sound-bank sequence")
    if head.startswith(b"IECS"):
        return AssetType(".hd", "soundbank", description="Sony sound-bank header")
    if head.startswith((b"PiW", b"PIW")):
        return AssetType(".piw", "texture", "piw", "PIW image")
    if head.startswith(b"VAGp") and len(head) >= 48:
        length, rate = struct.unpack_from(">II", head, 12)
        if length and 1000 <= rate <= 192000:
            return AssetType(".vag", "audio", "vag", "PSX ADPCM / VAG")
    if head.startswith(b"\x80\x00") and len(head) >= 20 and head[4:7] == b"\x03\x12\x04" and head[7] in (1, 2):
        try:
            from koctool.codecs.adx import AdxDecoder
            AdxDecoder.read_header(io.BytesIO(head))
            return AssetType(".adx", "audio", "adx", "CRI ADX audio")
        except (ValueError, OSError, EOFError, struct.error):
            pass
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return AssetType(".wav", "audio", "wav", "WAVE audio")
    if head.startswith(b"fLaC"):
        return AssetType(".flac", "audio", "flac", "FLAC audio")
    if head.startswith(b"OggS"):
        return AssetType(".ogg", "audio", "ogg", "Ogg audio")
    if head.startswith(b"ID3") or (len(head) > 4 and head[0] == 255 and head[1] & 0xE0 == 0xE0
                                  and head[1] & 6 == 2 and head[1] & 24 != 8
                                  and head[2] & 0xF0 not in (0, 0xF0) and head[2] & 12 != 12):
        return AssetType(".mp3", "audio", "mp3", "MPEG audio")
    if head.startswith(b"AFS\0") and len(head) >= 16 and 0 < struct.unpack_from("<I", head, 4)[0] < 100000:
        return AssetType(".afs", "archive", "afs", "AFS archive")
    if head.startswith(b"\x7fELF") and head[4:7] == b"\x01\x01\x01":
        return AssetType(".elf", "executable", description="ELF executable / module")
    if head.startswith(b"\x00\x00\x01\xba"):
        # CRI stores its "Sofdec" signature in a private stream after the first
        # pack (offset 2080/4128 on the KOC II discs), well past the 256-byte head.
        probe = data[:min(size, 8192)] if not compressed else head
        sofdec = b"Sofdec" in probe or (len(head) > 4 and head[4] >> 4 == 2)  # MPEG-1 pack header
        return AssetType(".sfd" if sofdec else ".pss", "video", description="MPEG program stream")
    if head.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"BM", b"II*\0", b"MM\0*", b"GIF8")) or head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        try:
            from PIL import Image
            with Image.open(io.BytesIO(decompress_comp(data) if compressed else data)) as image:
                if image.format in RASTER_FORMATS:
                    return AssetType(RASTER_FORMATS[image.format], "image", image.format.lower(), image.format + " image")
        except (OSError, ValueError):
            pass
    if size <= 16 * 1024 * 1024:
        full = None
        if len(head) >= 16:
            n1, n2, text_len = struct.unpack_from("<3I", head)
            if ((n2 and text_len and 16 + n1 * 8 + n2 * 4 + text_len <= size)
                    or (n1 and n2 == 2 and text_len == 16)
                    or (n1 and head[4:16] == bytes(12))):
                try:
                    full = decompress_comp(data) if compressed else data[:size]
                    parsed = parse_text(full, alignment)
                    return AssetType(".koctext", "text", parsed["structure"], "KOC text table " + parsed["structure"], parsed)
                except ValueError:
                    pass
        if head and _text_prefix(head):
            full = (decompress_comp(data) if compressed else data[:size]) if full is None else full
            encodings = ("utf-16",) if head.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8", "cp932")
            if head.startswith(b"\xef\xbb\xbf"):
                encodings = ("utf-8-sig",)
            for encoding in encodings:
                try:
                    text = full.decode(encoding)
                except UnicodeDecodeError:
                    continue
                if text and all(c.isprintable() or c in "\r\n\t\u3000" for c in text):
                    if technical := technical_text(text):
                        return AssetType('.bin', 'binary', *technical)
                    info = {"structure": "plain", "encoding": encoding, "text_data_start": 0, "text_data_end": len(full)}
                    if encoding == "utf-16":
                        info.update(bom=full[:2], encoding="utf-16-le" if full.startswith(b"\xff\xfe") else "utf-16-be")
                    elif encoding == "utf-8-sig":
                        info.update(bom=full[:3], encoding="utf-8")
                    return AssetType(".koctext", "text", "plain", "Plain text", info)
                if (text.endswith("\0")
                        and all(c.isprintable() or c in "\0\r\n\t\u3000" for c in text)
                        and any(len(s.strip()) >= 3 for s in text.split("\0"))):
                    if technical := technical_text(text):
                        return AssetType('.bin', 'binary', *technical)
                    info = {"structure": "nul", "encoding": encoding, "text_data_start": 0, "text_data_end": len(full)}
                    if encoding == "utf-8-sig":
                        info.update(bom=full[:3], encoding="utf-8")
                    elif encoding == "utf-16":
                        info.update(bom=full[:2], encoding="utf-16-le" if full.startswith(b"\xff\xfe") else "utf-16-be")
                    return AssetType(".koctext", "text", "nul", "NUL-separated text", info)
    return UNKNOWN


def decoded_plan_entry(plan, index):
    """Decode the payload before the archive writer adds its separate padding chunks."""
    entry = plan.entries[index]
    raw = plan.payloads[index]
    if len(raw) > entry.block_size:
        raise ValueError(f'Archive entry {index + 1} exceeds its allocated block.')
    if entry.comp_flag:
        return decompress_comp(raw, max_output_size=entry.uncomp_size)
    if entry.uncomp_size > len(raw):
        raise ValueError(f'Archive entry {index + 1} is missing uncompressed data.')
    return bytes(raw[:entry.uncomp_size])


def decoded_entry(document, index):
    entry = document.entries[index]
    raw = bytes(document.data[entry.offset:entry.offset + entry.block_size])
    if len(raw) != entry.block_size:
        raise ValueError("Archive entry is truncated.")
    if entry.comp_flag:
        # Validate allocation bounds while decoding, without scanning every
        # compressed token a second time before decompression.
        return decompress_comp(raw, max_output_size=entry.uncomp_size)
    if entry.uncomp_size > len(raw):
        raise ValueError("Uncompressed entry is larger than its stored block.")
    return raw[:entry.uncomp_size]


def soundbank_body_size(header):
    if (len(header) >= 64 and header[:8] == b"IECSsreV"
            and header[16:24] == b"IECSdaeH" and struct.unpack_from("<I", header, 24)[0] <= len(header)):
        return struct.unpack_from("<I", header, 32)[0]
    return None
