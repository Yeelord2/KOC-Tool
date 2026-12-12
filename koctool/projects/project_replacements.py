"""Portable project assets with readable names and reversible archive edits."""

from dataclasses import dataclass, replace
from contextlib import contextmanager
from collections import OrderedDict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import weakref

from koctool.archive.archive_injection import ArchiveDocument, ArchivePlan, Replacement, parse_archive, build_archive, prepare_replacement
from koctool.codecs.LZSS import decompress_comp
from koctool.codecs.LZSS import inspect_comp
from koctool.archive.auto_replace import entry_filename
from koctool.projects.file_replacement import FileReplacement
from koctool.projects.output_iso import default_output_iso, resolve_output_iso


@dataclass(frozen=True)
class ArchiveEdit:
    base: ArchiveDocument
    replacements: dict
    game: str | None
    output_path: str | None
    baseline_replacement: str | None = None
    source: dict | None = None


def _editor_rows(record):
    result=[]
    for key in record.get('editor_rows',()):
        if (not isinstance(key,(list,tuple)) or len(key)!=3 or key[0] not in ('part','sound')
                or not isinstance(key[1],int if key[0]=='part' else str) or not isinstance(key[2],int)):
            raise ValueError('Invalid editor row identity in project.')
        result.append(tuple(key))
    return tuple(result)


def _editor_colours(record):
    result=[]
    for item in record.get('editor_colours',()):
        if not isinstance(item,(list,tuple)) or len(item)!=3:raise ValueError('Invalid editor colour record.')
        key,ref,value=item
        key=_editor_rows({'editor_rows':[key]})[0]
        if (key[0]!='part' or not isinstance(ref,(list,tuple)) or len(ref)!=4
                or not all(isinstance(v,int) for v in ref) or ref[0]<1 or ref[1]<0
                or not (ref[3] in (*range(6,15),17) and ref[2] in (0,1)
                        or ref[3] in (0,15) and 0<=ref[2]<5) or not isinstance(value,int)):
            raise ValueError('Invalid editor colour identity in project.')
        result.append((key,tuple(ref),value))
    return tuple(result)


def _face_category_order(record):
    order = record.get('face_category_order', ())
    if not isinstance(order, (list, tuple)):
        raise ValueError('Invalid Face category order in project.')
    if order:
        from koctool.model.head_order import validate_category_order
        validate_category_order(order, all_categories=True)
    return tuple(order)


def _head_row_order(record):
    # Retain the project field name used by existing head-only projects.
    from koctool.model.head_order import PART_ORDER_CATEGORIES
    result=[]
    for item in record.get('head_row_order',()):
        if not isinstance(item,(list,tuple)) or len(item)!=2:raise ValueError('Invalid head row identity metadata.')
        cat,order=item
        if type(cat) is not int or cat not in PART_ORDER_CATEGORIES or cat in dict(result) or not isinstance(order,(list,tuple)) or any(type(i) is not int for i in order) or sorted(order)!=list(range(len(order))):
            raise ValueError('Invalid head row identity metadata.')
        result.append((cat,tuple(order)))
    return tuple(result)


def _component(name):
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if (not name or name in (".", "..") or name[-1] in " ."
            or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name)
            or name.split(".")[0].upper() in reserved):
        raise ValueError(f"Unsafe archive filename: {name!r}")
    return name


def _iso_parts(key):
    parts = PurePosixPath(key.replace("\\", "/").strip("/")).parts
    if not parts:
        raise ValueError("Empty ISO path.")
    return tuple(_component(p) for p in parts)


def _owned(data):
    result = set(data.get("owned_assets", []))
    result.update(data.get("replacements", {}).values())
    for item in data.get("archive_edits", {}).values():
        if isinstance(item.get("base"), str):
            result.add(item["base"])
        if item.get("baseline_replacement"):
            result.add(item["baseline_replacement"])
        for row in item["entries"].values():
            if row.get("path"):result.add(row["path"])
            if row.get("creation"):result.add(row["creation"]["path"])
            if row.get("stored_path"):
                result.add(row["stored_path"])
    return result


def _read_iso_archive(source_iso, key):
    # Reuse the application's ISO directory parser, including its filename handling.
    from koctool.iso.reader import PS2ISOReader
    reader = PS2ISOReader(str(source_iso))
    reader.open()
    try:
        entry = reader.root_directory
        for part in _iso_parts(key):
            entry = next((item for item in entry.children if item.name.casefold() == part.casefold()), None)
            if entry is None:
                raise ValueError(f"Original archive is missing from the source ISO: {key}")
        from koctool.archive.source_mapping import region
        result = region(source_iso, entry.location * reader.SECTOR_SIZE, entry.size)
        if len(result) != entry.size:
            raise ValueError(f"Original archive is truncated in the source ISO: {key}")
        return result
    finally:
        reader.close()


def _fingerprint(data):
    from koctool.archive.source_mapping import fingerprint
    return fingerprint(data)


_BASE_FINGERPRINTS = {}
_SOURCE_FINGERPRINTS = OrderedDict()
# Reuse immutable baselines still owned by open editors/projects; never keep
# large archives alive solely for a cache. A changed file stamp invalidates them.
_SOURCE_DOCUMENTS = weakref.WeakValueDictionary()


def _remember_base_fingerprint(document, fingerprint):
    # Immutable bytes and private disk-backed snapshots retain their verified
    # identity. Live source mappings/bytearrays must still be hashed each time.
    from koctool.archive.source_mapping import immutable
    if immutable(document.data):
        key = id(document)
        def forget(ref):
            if _BASE_FINGERPRINTS.get(key, (None,))[0] is ref:
                _BASE_FINGERPRINTS.pop(key, None)
        _BASE_FINGERPRINTS[key] = (weakref.ref(document, forget), fingerprint)
    return fingerprint


def _base_fingerprint(document):
    cached = _BASE_FINGERPRINTS.get(id(document))
    if cached is not None and cached[0]() is document:
        return cached[1]
    return _remember_base_fingerprint(document, _fingerprint(document.data))


def _stat_stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _file_stamp(path):
    try:
        info = Path(path).stat()
    except FileNotFoundError:
        return None
    return _stat_stamp(info)


def _hash_file(path):
    digest = hashlib.sha256()
    path_before = _file_stamp(path)
    with open(path, 'rb') as handle:
        before = _stat_stamp(os.fstat(handle.fileno()))
        # Windows stat() and fstat() report different ctime semantics. Compare
        # path and handle identity/size/mtime, then each full stamp to itself.
        if path_before is None or before[:4] != path_before[:4]:
            raise ValueError(f'Replacement changed while saving: {path}')
        while chunk := handle.read(4 * 1024 * 1024):
            digest.update(chunk)
        if _stat_stamp(os.fstat(handle.fileno())) != before or _file_stamp(path) != path_before:
            raise ValueError(f'Replacement changed while saving: {path}')
    return digest.hexdigest(), path_before


def _read_source_archive(source_iso, key):
    before = _file_stamp(source_iso)
    original = _read_iso_archive(source_iso, key)
    fingerprint = _fingerprint(original)
    if _file_stamp(source_iso) != before:
        raise ValueError('Source ISO changed while reading its original archive.')
    if before is not None:
        identity = (str(Path(source_iso).resolve()).casefold(), key.casefold())
        _SOURCE_FINGERPRINTS[identity] = (before, fingerprint)
        _SOURCE_FINGERPRINTS.move_to_end(identity)
        while len(_SOURCE_FINGERPRINTS) > 16:
            _SOURCE_FINGERPRINTS.popitem(last=False)
    return original, fingerprint


def _source_document(source_iso, key, game):
    stamp = _file_stamp(source_iso)
    identity = (str(Path(source_iso).resolve()).casefold(), key.casefold(), game, stamp)
    existing = _SOURCE_DOCUMENTS.get(identity) if stamp is not None else None
    if existing is not None:
        return existing, _base_fingerprint(existing)
    original, fingerprint = _read_source_archive(source_iso, key)
    document = parse_archive(original, game)
    _remember_base_fingerprint(document, fingerprint)
    if stamp is not None and _file_stamp(source_iso) == stamp:
        _SOURCE_DOCUMENTS[identity] = document
    return document, fingerprint


def _source_fingerprint(source_iso, key):
    identity = (str(Path(source_iso).resolve()).casefold(), key.casefold())
    cached = _SOURCE_FINGERPRINTS.get(identity)
    if cached is not None and cached[0] == _file_stamp(source_iso):
        _SOURCE_FINGERPRINTS.move_to_end(identity)
        return cached[1]
    return _read_source_archive(source_iso, key)[1]


def _source_for_edit(source_iso, key, edit, root):
    expected = _base_fingerprint(edit.base)
    if _source_fingerprint(source_iso, key) == expected:
        return {"kind": "iso", "entry": key, **expected}, None
    baseline = edit.baseline_replacement
    if baseline:
        path = Path(baseline).resolve()
        if (not path.is_relative_to(root.resolve()) and not path.is_relative_to(Path(tempfile.gettempdir()).resolve())
                and _fingerprint(path.read_bytes()) == expected):
            return {"kind": "file", "path": str(path), **expected}, str(path)
    raise ValueError(f"The editing baseline for {key} differs from the source ISO. A persistent original archive outside the project assets is required; no original copy will be saved.")


def _remove_empty_parents(root, paths):
    parents = set()
    for path in paths:
        for parent in path.parents:
            if parent == root or not parent.is_relative_to(root):
                break
            parents.add(parent)
    internal = root / ".internal"
    if internal.exists():
        _check_links(internal, root)
        parents.update(p for p in internal.rglob("*") if p.is_dir())
        parents.add(internal)
    for parent in sorted(parents, key=lambda p: len(p.parts), reverse=True):
        _check_links(parent, root)
        if not parent.is_dir():
            continue
        try:
            parent.rmdir()
        except FileNotFoundError:
            pass
        except OSError:
            if parent.exists() and any(parent.iterdir()):
                continue
            raise


def _check_links(path, root):
    if not path.is_relative_to(root):
        raise ValueError("Project asset escapes its folder.")
    for item in (path, *path.parents):
        if item.is_symlink() or getattr(item, "is_junction", lambda: False)():
            raise ValueError(f"Linked project asset paths are not supported: {item}")
        if item == root:
            break


def _discard_installed(target, root, contents=()):
    _check_links(target, root)
    if not target.is_dir():
        target.unlink(missing_ok=True)
        return
    allowed = {target.joinpath(*PurePosixPath(name).parts) for name in contents}
    children = list(target.rglob("*"))
    for child in children:
        _check_links(child, root)
        if child.is_file() and child not in allowed:
            raise ValueError(f"Unmanaged file prevents project recovery: {child}")
    for child in sorted(children, key=lambda p: len(p.parts), reverse=True):
        child.rmdir() if child.is_dir() else child.unlink()
    target.rmdir()


def _recover(project, root):
    recovered = False
    for folder in project.parent.glob(f".{project.stem}-save-*"):
        journal = folder / "journal.json"
        if not folder.is_dir() or folder.is_symlink() or getattr(folder, "is_junction", lambda: False)() or not journal.is_file():
            continue
        record = json.loads(journal.read_text(encoding="utf-8"))
        if record.get("project") != str(project):
            continue
        current = json.loads(project.read_text(encoding="utf-8")) if project.exists() else {}
        if current.get("save_id") != folder.name:
            for row in reversed(record["assets"]):
                parts = tuple(_component(p) for p in PurePosixPath(row["name"]).parts)
                target, backup, staged = root.joinpath(*parts), folder.joinpath("old", *parts), folder.joinpath("new", *parts)
                _check_links(target, root)
                _check_links(backup, folder)
                if backup.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists() and (backup.is_dir() or target.is_dir()):
                        _discard_installed(target, root, row.get("contents", ()))
                    os.replace(backup, target)
                elif not row["existed"] and row["install"] and not staged.exists():
                    _discard_installed(target, root, row.get("contents", ()))
            recovered = True
        if folder.resolve().parent == project.parent and folder.name.startswith(f".{project.stem}-save-"):
            shutil.rmtree(folder)
            _remove_empty_parents(root, [root / row["name"] for row in record["assets"]])
    return recovered


@contextmanager
def _locked_project(project_path):
    from koctool.projects.project_lock import project_lock
    project = Path(project_path).resolve()
    root = project.parent / (project.stem + ".assets")
    with project_lock(project):
        yield _recover(project, root)


def save_project(project_path, project_name, source_iso, replacements, archive_edits, comments, *, output_iso=None, progress=None, text_width="full", edit_mode_defaults_version=0, game_serial=None):
    if text_width not in ('full','half'):raise ValueError('Unknown text width.')
    if type(edit_mode_defaults_version) is not int or edit_mode_defaults_version not in (0,1):raise ValueError('Invalid Edit Mode defaults setting.')
    if progress:progress('Preparing project save…', 0)
    with _locked_project(project_path):
        return _save_project(project_path, project_name, source_iso, replacements, archive_edits, comments, output_iso=output_iso, progress=progress, text_width=text_width, edit_mode_defaults_version=edit_mode_defaults_version, game_serial=game_serial)


def _save_project(project_path, project_name, source_iso, replacements, archive_edits, comments, *, output_iso=None, progress=None, text_width="full", edit_mode_defaults_version=0, game_serial=None):
    output_iso=resolve_output_iso(output_iso or default_output_iso(source_iso),source_iso,project_path)
    total = 1 + len(replacements.keys() - archive_edits.keys()) + sum(2 + len(e.replacements) for e in archive_edits.values())
    completed = 0
    def report(message, advance=0):
        nonlocal completed
        completed += advance
        if progress:progress(message, 100 * completed / total)
    project = Path(project_path).resolve()
    root = project.parent / (project.stem + ".assets")
    old = json.loads(project.read_text(encoding="utf-8")) if project.exists() else {}
    owned = set()
    for value in _owned(old):
        candidate = Path(value)
        candidate = candidate if candidate.is_absolute() else project.parent / candidate
        if candidate.is_relative_to(root):
            _check_links(candidate, root)
        candidate = candidate.resolve()
        if candidate.is_relative_to(root.resolve()):
            owned.add(candidate)
    internal = root / ".internal"
    if internal.exists():
        _check_links(internal, root)
        legacy_lock = internal / "project.lock"
        if legacy_lock.is_file():
            owned.add(legacy_lock)
        for path in internal.rglob("*"):
            _check_links(path, root)
            if path.is_file() and path.resolve() not in owned:
                raise ValueError(f"Unrecognized file in the obsolete .internal folder: {path}. Move it out before saving.")
    transaction = Path(tempfile.mkdtemp(prefix=f".{project.stem}-save-", dir=project.parent))
    planned, retained, used, encoded, saved_replacements, saved_edits = {}, {}, set(), {}, {}, {}
    directory_replacements = set()
    file_to_directories = set()

    def relative(path):
        return os.path.relpath(path, project.parent)

    def stage(parts, *, data=None, source=None):
        target = root.joinpath(*parts)
        _check_links(target, root)
        if not target.resolve().is_relative_to(root.resolve()):
            raise ValueError("Project asset path escapes its asset folder.")
        if str(target).casefold() in used:
            raise ValueError(f"Duplicate replacement filename: {target.name}")
        if any(target in p.parents or p in target.parents for p in planned.keys() | retained.keys()):
            raise ValueError(f"Conflicting archive and replacement-folder names: {target.name}")
        if target.is_dir():
            for existing in target.rglob("*"):
                _check_links(existing, root)
                if existing.is_file() and existing.resolve() not in owned:
                    raise ValueError(f"Move the unmanaged file out of the old archive folder before saving: {existing}")
            directory_replacements.add(target)
        elif target.exists() and target.resolve() not in owned:
            raise ValueError(f"An unmanaged file already exists at {target}. Move it before saving.")
        for parent in target.parents:
            if parent == root:
                break
            if parent.is_file():
                if parent.resolve() not in owned:
                    raise ValueError(f"An unmanaged file blocks the archive folder: {parent}")
                file_to_directories.add(parent)
        checksum = hashlib.sha256(data).hexdigest() if source is None else None
        if target.is_file():
            same_source = source is not None and Path(source).resolve() == target.resolve()
            if same_source or source is None and target.stat().st_size == len(data):
                existing, stamp = _hash_file(target)
                if same_source or existing == checksum:
                    retained[target] = stamp
                    used.add(str(target).casefold())
                    return target, existing
        temporary = transaction / "new" / Path(*parts)
        temporary.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with temporary.open("wb") as output:
            if source is None:
                view = memoryview(data)
                for start in range(0, len(view), 4 * 1024 * 1024):
                    chunk = view[start:start + 4 * 1024 * 1024]
                    output.write(chunk)
            else:
                with open(source, "rb") as incoming:
                    before = os.fstat(incoming.fileno())
                    while chunk := incoming.read(4 * 1024 * 1024):
                        output.write(chunk)
                        digest.update(chunk)
                    after = os.fstat(incoming.fileno())
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise ValueError(f"Replacement changed while saving: {source}")
            output.flush()
            os.fsync(output.fileno())
        planned[target] = temporary
        used.add(str(target).casefold())
        return target, checksum if checksum is not None else digest.hexdigest()

    installed, backups = [], []
    committed = False
    try:
        names = [_iso_parts(key)[-1].casefold() for key in archive_edits]
        if len(set(names)) != len(names):
            raise ValueError("Two edited archives have the same filename; save them in separate projects.")
        for key, path in replacements.items():
            if key in archive_edits:
                continue
            report(f'Saving {PurePosixPath(key).name}…', 1)
            if isinstance(path, FileReplacement):
                public, _ = stage(('replacements', *_iso_parts(key)), data=path.data)
                saved_replacements[key] = str(public)
                continue
            if isinstance(path, ArchivePlan):
                raise ValueError(f"In-memory archive has no replacement entries: {key}")
            external = Path(path).resolve()
            if not external.is_file():
                raise ValueError(f"Replacement is missing: {path}")
            if external.is_relative_to(root):
                if external not in owned:
                    raise ValueError(f"Unmanaged whole-file replacement in project assets: {path}")
                public, _ = stage(tuple(external.relative_to(root).parts), source=external)
                saved_replacements[key] = str(public)
                continue
            saved_replacements[key] = str(external)
        for key, edit in archive_edits.items():
            archive = _iso_parts(key)[-1]
            report(f'Checking original {archive}…')
            source, baseline = _source_for_edit(source_iso, key, edit, root)
            report(f'Original {archive} verified', 1)
            rows, changes = {}, {}
            taken = set()
            for index, value in edit.replacements.items():
                if index>=len(edit.base.entries) and not value.data:
                    if value.comp_flag or value.uncomp_size or value.creation:raise ValueError('Invalid reserved archive slot.')
                    rows[str(index)]={'empty':True,'append_group':value.append_group,'filename':value.filename,'uncomp_size':0,'comp_flag':0}
                    changes[index]=value;report('Reserved archive slot',1);continue
                own = f'file{index:04X}.bin' if index>=len(edit.base.entries) else entry_filename(edit.base, index)
                name = _component(value.filename or own)
                if name.casefold() in taken:
                    # (a file the disc holds twice follows its original with the original's replacement, which a
                    # save named after the original: the copy keeps its own name)
                    name = _component(own)
                taken.add(name.casefold())
                report(f'Saving {archive} / {name}…')
                prepared=value
                metadata={"uncomp_size":value.uncomp_size,"comp_flag":value.comp_flag,"filename":name,
                    "conversion":value.conversion,"editor_rows":value.row_keys,"editor_colours":value.row_colours,
                    "face_category_order":value.face_category_order,"head_row_order":value.head_row_order,
                    "added_parts":value.added_parts,"append_group":value.append_group}
                if value.painted_hair:
                    metadata["painted_hair"] = value.painted_hair
                if value.copy_from is not None:
                    original=_copied_entry(edit.base,index,value.copy_from)
                    if (original.data,original.uncomp_size,original.comp_flag)!=(value.data,value.uncomp_size,value.comp_flag):
                        raise ValueError('An appended asset no longer matches its original source.')
                    rows[str(index)]={**metadata,'copy_from':value.copy_from,'sha256':hashlib.sha256(value.data).hexdigest()}
                    changes[index]=value
                else:
                    asset=decompress_comp(value.data) if value.comp_flag else value.data
                    if value.asset_data is not None and value.asset_data!=asset:raise ValueError('Prepared asset and compressed replacement disagree.')
                    public,checksum=stage(('replacements',archive,name),data=asset)
                    rows[str(index)]={**metadata,'path':relative(public),'sha256':checksum}
                    changes[index]=replace(value,path=str(public),asset_data=asset,filename=name)
                if value.creation:
                    wire,size,flag=value.creation
                    original,original_hash=stage(('creation',archive,name),data=wire)
                    rows[str(index)]['creation']={'path':relative(original),'sha256':original_hash,'uncomp_size':size,'comp_flag':flag}
                report(f'Saved {archive} / {name}', 1)
            encoded[key] = {"source": source, "game": edit.game, "entries": rows,
                            "baseline_replacement": relative(baseline) if baseline else None}
            report(f'Validating {archive} replacements…')
            saved_replacements[key] = build_archive(edit.base, changes, edit.game)
            saved_edits[key] = ArchiveEdit(edit.base, changes, edit.game, None, baseline, source)
            from koctool.projects import replacement_cache
            for index, prepared in changes.items():
                if prepared.asset_data is None:continue
                replacement_cache.write(edit.base,index,prepared.asset_data,
                    "Compress" if prepared.comp_flag else "Store uncompressed",edit.game,prepared)
            report(f'{archive} ready', 1)
        manifest = {"edit_mode_defaults_version":edit_mode_defaults_version,"text_width": text_width, "version": "5.0", "save_id": transaction.name, "project_name": project_name, "source_iso": str(source_iso), "output_iso": output_iso,
                    "replacements": {key: relative(path) for key, path in saved_replacements.items() if key not in saved_edits},
                    "archive_edits": encoded, "archive_comments": comments,
                    "owned_assets": [relative(path) for path in (*planned, *retained)]}
        if game_serial:
            manifest["game_serial"] = game_serial
        pending_manifest = transaction / "project.json"
        with pending_manifest.open("w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        collapsed = directory_replacements | file_to_directories
        targets = sorted((p for p in (owned - retained.keys()) | set(planned) | file_to_directories
                          if not any(parent in collapsed for parent in p.parents)), key=str)
        installs = {p: planned[p] for p in targets if p in planned}
        installs.update({p: transaction / "new" / p.relative_to(root) for p in file_to_directories})
        target_set=set(targets);descendants={target:[] for target in targets}
        for child in planned:
            for parent in child.parents:
                if parent in target_set:descendants[parent].append(child.relative_to(parent).as_posix())
        journal = {"project": str(project), "assets": [
            {"name": target.relative_to(root).as_posix(), "existed": target.exists(), "install": target in installs,
             "contents": descendants[target]}
            for target in targets]}
        contents = {root / row["name"]: row["contents"] for row in journal["assets"]}
        with (transaction / "journal.json").open("w", encoding="utf-8") as handle:
            json.dump(journal, handle)
            handle.flush()
            os.fsync(handle.fileno())
        for target, stamp in retained.items():
            if _file_stamp(target) != stamp:
                raise ValueError(f'Replacement changed while saving: {target}')
        # Stage every byte before changing existing assets; retain backups until manifest commit.
        report('Committing project and changed assets…')
        for target in targets:
            if target.exists():
                backup = transaction / "old" / target.relative_to(root)
                backup.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, backup)
                backups.append((target, backup))
            if target in installs:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(installs[target], target)
                installed.append(target)
        os.replace(pending_manifest, project)
        committed = True
    except BaseException:
        for target in reversed(installed):
            _discard_installed(target, root, contents[target])
        for target, backup in reversed(backups):
            os.replace(backup, target)
        raise
    finally:
        # Only this freshly created transaction directory is ever recursively removed.
        if transaction.parent.resolve() == project.parent and transaction.name.startswith(f".{project.stem}-save-"):
            # If rollback itself failed, retain the backups for recovery.
            if committed or all(not backup.exists() for _, backup in backups):
                shutil.rmtree(transaction)
    _remove_empty_parents(root, owned | set(planned))
    report('Project saved', 1)
    return saved_replacements, saved_edits


def load_project_assets(project_path, data, *, source_iso=None, progress=None, cancelled=None):
    with _locked_project(project_path) as recovered:
        if recovered:
            data = json.loads(Path(project_path).read_text(encoding="utf-8"))
        return _load_project_assets(project_path, data, source_iso=source_iso,progress=progress,cancelled=cancelled)


def _load_project_assets(project_path, data, *, source_iso=None, progress=None, cancelled=None):
    parent = Path(project_path).resolve().parent
    total=sum(2+len(item['entries']) for item in data.get('archive_edits',{}).values()) or 1
    completed=0

    def report(message):
        if cancelled is not None and cancelled.is_set():
            from concurrent.futures import CancelledError
            raise CancelledError()
        if progress:progress(message,100*completed/total)

    report('Checking project assets…')

    def path(value):
        if not isinstance(value, str) or not value:
            raise ValueError("Invalid project replacement path.")
        result = Path(value)
        return str(result.resolve() if result.is_absolute() else (parent / result).resolve())

    replacements = {key: path(value) for key, value in data.get("replacements", {}).items()}
    for value in replacements.values():
        if not Path(value).is_file():
            raise ValueError(f"Project replacement is missing: {value}")
    edits = {}
    for key, item in data.get("archive_edits", {}).items():
        report(f'Reading {PurePosixPath(key).name}…')
        memory_only = data.get("version") == "5.0"
        if key not in replacements and not memory_only:
            raise ValueError("Archive edit has no rebuilt ISO replacement.")
        game = item.get("game")
        source = item.get("source")
        if source:
            if source['kind'] == 'iso':
                base, fingerprint = _source_document(source_iso or path(data['source_iso']), source['entry'], game)
            else:
                original = Path(path(source['path'])).read_bytes()
                fingerprint = _fingerprint(original)
                base = parse_archive(original, game)
                _remember_base_fingerprint(base, fingerprint)
            if fingerprint != {k: source[k] for k in ("size", "sha256")}:
                raise ValueError(f"Original archive changed: {key}. Use the project's original source ISO/archive.")
            if not memory_only:
                rebuilt = parse_archive(Path(replacements[key]).read_bytes(), game)
                if len(rebuilt.entries) != len(base.entries):
                    raise ValueError(f"Saved archive entry count changed: {key}")
        else:
            if memory_only:
                raise ValueError("Saved archive has no original source descriptor.")
            base = parse_archive(Path(path(item["base"])).read_bytes(), game)
        changes = {}
        completed+=1
        for number, record in item["entries"].items():
            index = int(number)
            if not 0 <= index <= 0xffff or index>=len(base.entries) and (not memory_only or base.game_format not in ('koc1','koc2') and base.kind!='afs'):
                raise ValueError("Saved replacement entry index is out of range.")
            if record.get('empty'):
                if index<len(base.entries) or record.get('comp_flag')!=0 or record.get('uncomp_size')!=0 or record.get('creation'):
                    raise ValueError('Invalid reserved archive slot.')
                changes[index]=Replacement(b'',0,0,filename=record.get('filename',''),append_group=record.get('append_group',1))
                completed+=1;continue
            if record.get('copy_from') is not None:
                prepared=_copied_entry(base,index,record['copy_from'])
                if (hashlib.sha256(prepared.data).hexdigest()!=record['sha256'] or prepared.comp_flag!=record['comp_flag']
                        or prepared.uncomp_size!=record['uncomp_size']):raise ValueError('An appended asset source changed.')
                changes[index]=replace(prepared,filename=record.get('filename',''),append_group=record.get('append_group',1),
                    row_keys=_editor_rows(record),row_colours=_editor_colours(record),face_category_order=_face_category_order(record),
                    head_row_order=_head_row_order(record),added_parts=_added_parts(record),creation=_creation(record,path),copy_from=record['copy_from'])
                completed+=1;continue
            filename=path(record['path'])
            report(f'Loading {Path(filename).name}…')
            if memory_only:
                asset = Path(filename).read_bytes()
                if hashlib.sha256(asset).hexdigest() != record["sha256"]:
                    raise ValueError(f"Saved replacement asset changed: {filename}")
                from koctool.projects import replacement_cache
                mode="Compress" if record["comp_flag"] else "Store uncompressed"
                prepared=replacement_cache.read(base,index,asset,mode,filename,game)
                cached=prepared is not None
                if prepared is None:
                    report(f'Preparing {Path(filename).name}…')
                    prepared=prepare_replacement(base,index,asset,mode,filename,game)
                if ((prepared.uncomp_size, prepared.comp_flag) != (record["uncomp_size"], record["comp_flag"])
                        or (decompress_comp(prepared.data) if prepared.comp_flag else prepared.data) != asset):
                    raise ValueError(f"Saved replacement metadata or payload changed: {filename}")
                if not cached:replacement_cache.write(base,index,asset,mode,game,prepared)
                changes[index] = replace(prepared, asset_data=asset, filename=record.get("filename", ""),
                                         conversion=record.get("conversion", ""),row_keys=_editor_rows(record),row_colours=_editor_colours(record),face_category_order=_face_category_order(record),head_row_order=_head_row_order(record),added_parts=_added_parts(record),append_group=record.get("append_group",1),creation=_creation(record,path))
                completed+=1
                continue
            if source:
                entry = rebuilt.entries[index]
                if (entry.uncomp_size, entry.comp_flag) != (record["uncomp_size"], record["comp_flag"]):
                    raise ValueError(f"Saved replacement metadata changed: {filename}")
                wire = bytes(rebuilt.data[entry.offset:entry.offset + entry.block_size])
                end = inspect_comp(wire)[1] if entry.comp_flag else entry.uncomp_size
                wire = wire[:end]
            else:
                wire = Path(path(record.get("stored_path", record["path"]))).read_bytes()
            asset = None
            if source or "stored_path" in record:
                asset = Path(filename).read_bytes()
                if (hashlib.sha256(asset).hexdigest() != record["sha256"]
                        or asset != (decompress_comp(wire) if record["comp_flag"] else wire)):
                    raise ValueError(f"Saved archive and replacement asset disagree: {filename}")
            changes[index] = Replacement(wire, record["uncomp_size"], record["comp_flag"], filename,
                                         asset, record.get("filename", ""), record.get("conversion", ""),_editor_rows(record),_editor_colours(record),_face_category_order(record),_head_row_order(record),_added_parts(record),record.get("append_group",1),_creation(record,path))
            completed+=1
        from koctool.model.painted_hair import records as hair_records
        for number, record in item["entries"].items():
            if record.get('painted_hair'):
                index = int(number)
                changes[index] = replace(changes[index], painted_hair=hair_records(record['painted_hair']))
        report(f'Checking {PurePosixPath(key).name} replacements…')
        plan = build_archive(base, changes, game)
        if not memory_only:
            with open(replacements[key], "rb") as built:
                for chunk in plan.chunks:
                    if built.read(len(chunk)) != chunk:
                        raise ValueError(f"Saved archive and replacement entries disagree: {key}")
                if built.read(1):
                    raise ValueError(f"Saved archive has an unexpected trailer: {key}")
        baseline = path(item["baseline_replacement"]) if item.get("baseline_replacement") else None
        if baseline and not Path(baseline).is_file():
            raise ValueError(f"Original replacement archive is missing: {baseline}")
        edits[key] = ArchiveEdit(base, changes, game, None, baseline, source)
        replacements[key] = plan
        completed+=1
    report('Project assets ready')
    comments = {str(key): {int(index): value for index, value in rows.items()}
                for key, rows in data.get("archive_comments", {}).items()}
    return replacements, edits, comments


def _added_parts(record):
    from koctool.model.part_additions import validate_defaults
    return validate_defaults(record.get('added_parts',()))


def _creation(record,path):
    value=record.get('creation')
    if value is None:return ()
    data=Path(path(value['path'])).read_bytes()
    if hashlib.sha256(data).hexdigest()!=value['sha256']:raise ValueError('An added asset creation default changed on disk.')
    size,flag=value['uncomp_size'],value['comp_flag']
    if type(size) is not int or size<0 or flag not in (0,1):raise ValueError('Invalid asset creation default.')
    if flag:
        actual,end=inspect_comp(data)
        if end!=len(data) or actual>size:raise ValueError('Invalid compressed asset creation default.')
    elif size!=len(data):raise ValueError('Invalid asset creation default size.')
    return data,size,flag


def _copied_entry(base,index,origin):
    if type(origin) is not int or not 0<=origin<len(base.entries) or index<len(base.entries) or base.game_format not in ('koc1','koc2') and base.kind!='afs':
        raise ValueError('Invalid appended asset source.')
    entry=base.entries[origin];data=bytes(base.data[entry.offset:entry.offset+entry.block_size])
    if not entry.comp_flag:data=data[:entry.uncomp_size]
    return prepare_replacement(base,index,data,'Already compressed' if entry.comp_flag else 'Store uncompressed',game_format=base.game_format)
