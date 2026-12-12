"""Convert an explicitly selected asset to its archive entry's native format."""
from koctool.archive.file_ids import format_file_id

from dataclasses import replace
import io
from pathlib import Path

from koctool.archive.archive_injection import prepare_replacement
from koctool.archive.file_types import detect_asset, decoded_entry, AssetType
from koctool.codecs.LZSS import decompress_comp, inspect_comp


def entry_filename(document, index, asset_type=None):
    entry = document.entries[index]
    if entry.filename:
        return entry.filename.replace("\\", "/").split("/")[-1]
    info = asset_type or detect_asset(decoded_entry(document, index))
    return f"file{format_file_id(index + 1)}{info.extension}"


def prepare_auto_replacement(document, index, data, mode="Match original", path="", game_format=None,
                             *, picture_index=None, target_type=None, keep=None):
    """``keep``: an image put into a texture picture keeps these palette entries ({index: colour shown}: the ones
    the game recolours, image_conversion.image_to_texture)."""
    original = decoded_entry(document, index)
    target = target_type or detect_asset(original)
    source_comp = Path(path).suffix.lower() == ".comp" or mode == "Already compressed"
    if source_comp:
        _, end = inspect_comp(data)
        if any(data[end:]):
            raise ValueError("Nonzero data follows the compressed replacement's end marker.")
    payload = decompress_comp(data) if source_comp else bytes(data)
    source = detect_asset(payload)
    if source.family == "binary":
        try:
            from PIL import Image
            with Image.open(io.BytesIO(payload)) as img:
                source = AssetType("." + img.format.lower(), "image", img.format.lower())
        except (OSError, ValueError):
            pass
    suffix = Path(path).suffix.lower()
    description = "Native format"
    if payload == original and (target.format not in ("koc1", "koc2") or target.format == (game_format or target.format)):
        packaging = "Compress" if mode == "Already compressed" else mode
        prepared = prepare_replacement(document, index, payload, packaging, path, game_format)
        asset = decompress_comp(prepared.data) if prepared.comp_flag else prepared.data
        return replace(prepared, asset_data=asset, filename=entry_filename(document, index, target), conversion="Unchanged payload")
    if target.family == "model" and target.format.startswith("draw-"):
        from koctool.model.draw_models import parse_draw_stream
        if source.format != target.format or not parse_draw_stream(payload):
            raise ValueError("This entry needs native DMA/VIF geometry in the same format. Wrapped wrestler MDLs and OBJ/FBX conversion are not compatible with this container.")
        description = "Native DMA/VIF geometry"
    elif target.family == "model":
        from koctool.codecs.koc_assets import convert_model_bytes, parse_model
        destination = game_format or target.format
        if suffix in (".obj", ".fbx") and not source_comp:
            from koctool.model.model_exchange import convert_mesh_bytes
            payload = convert_mesh_bytes(payload, suffix[1:], destination, template=original)
            description = f"{suffix[1:].upper()} to {destination.upper()} MDL"
        elif source.family == "model":
            parsed = parse_model(payload)
            if parsed.format != destination:
                payload = convert_model_bytes(payload, destination)[0]
                description = f"{parsed.format.upper()} to {destination.upper()} MDL"
        else:
            raise ValueError("This entry requires a KOC MDL, or a compatible OBJ/FBX model.")
        payload = payload[:parse_model(payload).payload_size]
    elif target.family == "texture" and target.format in ("koc1", "koc2"):
        from koctool.conversion.image_conversion import convert_image_bytes
        from koctool.codecs.koc_assets import parse_texture
        destination = game_format or target.format
        if source.family not in ("texture", "image"):
            raise ValueError("This entry requires a KOC TM2 or a supported image file.")
        parsed = parse_texture(original)
        if source.family == "image" and len(parsed.pictures) != 1 and picture_index is None:
            raise ValueError(f"This texture has {len(parsed.pictures)} pictures. Choose a picture in Image Converter and use the original TM2 as its template.")
        payload = convert_image_bytes(payload, destination, template=original,
                                      picture_index=picture_index or 0, keep=keep)
        description = f"{source.format.upper()} to {destination.upper()} TM2"
    elif target.family == "audio":
        from koctool.conversion.audio_conversion import convert_audio_bytes, probe_audio_bytes
        if source.family != "audio":
            raise ValueError("This entry requires a supported audio file.")
        info = probe_audio_bytes(original, target.format)
        supplied = probe_audio_bytes(payload, source.format)
        if (source.format, supplied.sample_rate, supplied.channels) != (target.format, info.sample_rate, info.channels):
            payload,_ = convert_audio_bytes(payload, target.format, source_format=source.format,
                sample_rate=info.sample_rate, channels=info.channels, name='converted')
            description = f"{source.format.upper()} to {target.format.upper()}, {info.sample_rate} Hz, {info.channels} channel(s)"
    elif target.family == "image":
        from koctool.conversion.image_conversion import convert_image_bytes
        if source.family not in ("image", "texture"):
            raise ValueError("This entry requires a supported image or TM2 texture.")
        payload = convert_image_bytes(payload, "jpg" if target.format == "jpeg" else target.format)
        description = f"{source.format.upper()} to {target.format.upper()}"
    elif target.family != "binary" and (source.family, source.format) != (target.family, target.format):
        raise ValueError(f"Automatic conversion to {target.description or target.extension} is not supported.")
    packaging = mode
    if source_comp and payload == decompress_comp(data) and mode in ("Already compressed", "Match original") and document.kind != "afs":
        packaging = "Already compressed"
        prepared = prepare_replacement(document, index, data, packaging, path, game_format)
    else:
        if packaging == "Already compressed":
            packaging = "Compress" if document.kind != "afs" else "Match original"
        prepared = prepare_replacement(document, index, payload, packaging, path, game_format)
    asset = decompress_comp(prepared.data) if prepared.comp_flag else prepared.data
    return replace(prepared, asset_data=asset, filename=entry_filename(document, index, target), conversion=description)
