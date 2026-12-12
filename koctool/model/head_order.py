"""Native part-menu order changes without changing physical model IDs."""
from collections import Counter, defaultdict
from dataclasses import replace
import struct
from koctool.model.edit_text import parse_catalog

HEAD_CATEGORIES = (0, 15)
PART_ORDER_CATEGORIES = tuple(range(25))
HEAD_REFS = ('part', 'part_palette', 'part_head_flags', 'part_head_glasses','part_mask','part_availability','part_source','part_model','part_subgroup','part_link_index','part_colour_group','part_palette_mode')
PART_ORDER_REFS = (*HEAD_REFS, 'part_link_category')


def identities(rows):
    counts = defaultdict(int)
    result = []
    for row in rows:
        source = row['source']
        result.append(row.get('_identity',(source, counts[source])))
        counts[source] += 1
    return result


def corresponding_index(current, original, index):
    identity = identities(current)[index]
    try:
        return identities(original).index(identity)
    except ValueError as exc:
        raise ValueError('This head has no matching original catalogue entry.') from exc


def original_categories(assets):
    from koctool.archive.file_types import decoded_entry
    source = assets.text
    document = source.original_document
    data = decoded_entry(document, source.number - 1)
    header = decoded_entry(document, source.header_number - 1) if source.header_number else None
    additions=getattr(source.replacements.get(source.number-1),'added_parts',())
    if additions:
        from koctool.model.part_additions import extended_defaults
        if header is None:data=extended_defaults(data,additions)
        else:
            from koctool.model.part_additions import append_legacy
            for cat,index,record,name in additions:
                data,header,_=append_legacy(data,header,cat,bytes.fromhex(record),name)
    return parse_catalog(data, header)


def validate_order(rows, order):
    if len(order) != len(rows) or sorted(order) != list(range(len(rows))):
        raise ValueError('List order must contain every entry exactly once.')
    aliases = defaultdict(list)
    for index in order:
        aliases[rows[index].get('_identity',(rows[index]['source'],0))[0]].append(index)
    if any(indices != sorted(indices) for indices in aliases.values()):
        raise ValueError('Repeated entries for the same source must keep their relative order.')


def part_order_group(cat, row):
    return row["link_index"] if cat == 17 else row["subgroup"]


def part_order_groups(data, rows, cat=0):
    """List selectable rows by native subgroup and identify safe drag targets."""
    counts = Counter(row['source'] for row in rows)
    groups = defaultdict(list)
    movable = set()
    for index, row in enumerate(rows):
        flag = struct.unpack_from('<H', data, row['offset'] + 26)[0]
        if not row['name'].strip() or not row['mask'] or flag in (2, 3) or row['link_category'] < -1:
            continue
        groups[part_order_group(cat, row)].append(index)
        # Native link resets use row zero. Save lookups can take the first
        # matching selector, so retain every alias at its original position.
        if (index or cat in (1, 2, 3, 4, 5, 18)) and counts[row['source']] == 1:
            movable.add(index)
    return dict(sorted(groups.items())), movable


def validate_part_orders(data, orders):
    groups = parse_catalog(data)
    for cat, order in orders.items():
        if cat not in PART_ORDER_CATEGORIES or str(cat) not in groups:
            raise ValueError('This part list does not support reordering.')
        rows = groups[str(cat)]
        validate_order(rows, order)
        _, movable = part_order_groups(data, rows, cat)
        if any(new != old and (new not in movable or old not in movable or
                               part_order_group(cat, rows[new]) != part_order_group(cat, rows[old]))
               for new, old in enumerate(order)):
            raise ValueError('Part order must keep pinned rows in place and move parts within their category.')


def reorder_catalogue(data, header, plans, *, identity_rows=None):
    """plans: category -> (old row indices in new order, old index -> group)."""
    categories = parse_catalog(data, header)
    output = bytearray(data)
    width = 32 if header is None else 64
    maps = {}
    for cat, (order, groups) in plans.items():
        if cat not in (HEAD_CATEGORIES if header is not None else PART_ORDER_CATEGORIES):
            raise ValueError('This part list does not support reordering.')
        rows = categories[str(cat)]
        validate_order(identity_rows[cat] if identity_rows else rows, order)
        if groups and (header is not None or cat != 0):
            raise ValueError('This game has no editable categories for this head list.')
        if any(index not in range(len(rows)) or not 0 <= group < 8 for index, group in groups.items()):
            raise ValueError('Invalid native Face category.')
        maps[cat] = {old: new for new, old in enumerate(order)}
        for new, old in enumerate(order):
            target, source = rows[new]['offset'], rows[old]['offset']
            output[target:target + width] = data[source:source + width]
            if old in groups:
                output[target + 7] = groups[old]

    # Catalogue cross-links use row indices, not physical part IDs.
    for rows in parse_catalog(output, header).values():
        for row in rows:
            link = row['link_category']
            cat = link if link >= 0 else -link - 3 if link < -2 else None
            if cat in maps and row['link_index'] in maps[cat]:
                struct.pack_into('<H', output, row['offset'] + (10 if header is None else 56),
                                 maps[cat][row['link_index']])

    # Red/Green entrance faces also carry their parent Match row at +32.
    if header is not None and 0 in maps:
        for row in parse_catalog(output, header)['15']:
            offset = row['offset'] + 32
            parent = struct.unpack_from('<I', output, offset)[0]
            if parent in maps[0]:
                struct.pack_into('<I', output, offset, maps[0][parent])
    return bytes(output), maps


def remap_ref(ref, maps):
    if ref.kind == 'fixed' and ref.file == 1449 and ref.index in maps.get('face_categories', {}):
        return replace(ref, index=maps['face_categories'][ref.index])
    if ref.kind in PART_ORDER_REFS and ref.extra in maps:
        return replace(ref, index=maps[ref.extra].get(ref.index, ref.index))
    return ref


def remap_key(key, maps):
    if key and len(key) == 3 and key[0] == 'part' and key[1] in maps:
        return (key[0], key[1], maps[key[1]].get(key[2], key[2]))
    return key


def remap_replacement(value, maps):
    keys = tuple(remap_key(key, maps) for key in value.row_keys)
    colours = []
    for key, fields, colour in value.row_colours:
        number, index, size, cat = fields
        if cat in maps:
            index = maps[cat].get(index, index)
        colours.append((remap_key(key, maps), (number, index, size, cat), colour))
    colours = tuple(colours)
    return replace(value, row_keys=keys, row_colours=colours) if (
        keys != value.row_keys or colours != value.row_colours) else value


def remap_feedback(changes, maps, replacements):
    for name in ('original_text', 'saved_text'):
        setattr(changes, name, {remap_ref(ref, maps): value
                              for ref, value in getattr(changes, name).items()})
    changes.assets = {remap_key(key, maps): value for key, value in changes.assets.items()}
    changes.colours = {remap_key(key, maps): {remap_ref(ref, maps): colour
                       for ref, colour in values.items()} for key, values in changes.colours.items()}
    for asset in changes.assets.values():
        for name in ('before', 'after', 'saved'):
            setattr(asset, name, {address: replacements.get(id(value), value)
                                 for address, value in getattr(asset, name).items()})



# II hides subgroup 5 at EE 0x157780. Keep it fixed while the native
# restriction is active; the all-categories patch allows all eight to move.
FACE_CATEGORY_COUNT = 8
HIDDEN_FACE_CATEGORY = 5


def validate_category_order(order, *, all_categories=False):
    if (len(order) != FACE_CATEGORY_COUNT or
            any(type(i) is not int for i in order) or
            sorted(order) != list(range(FACE_CATEGORY_COUNT)) or
            (not all_categories and order[HIDDEN_FACE_CATEGORY] != HIDDEN_FACE_CATEGORY)):
        raise ValueError('Reorder the seven visible Face categories; the hidden category stays in its reserved slot.')


def category_identities(assets):
    value = assets.text.replacements.get(1448)
    order = tuple(getattr(value, 'face_category_order', ())) or tuple(range(FACE_CATEGORY_COUNT))
    validate_category_order(order, all_categories=True)
    return order


def category_ref_map(assets, order):
    menus = assets.text.menus.get(0, ())
    validate_category_order(order, all_categories=True)
    if assets.text.header is not None or len(menus) != FACE_CATEGORY_COUNT:
        raise ValueError('This game has no native Face categories to reorder.')
    return {menus[old]['offset']: menus[new]['offset'] for new, old in enumerate(order)}


def reorder_face_categories(data, menu_data, order, *, all_categories=False):
    from koctool.model.edit_text import menu_groups
    validate_category_order(order, all_categories=all_categories)
    menus = menu_groups(menu_data).get(0, ())
    if len(menus) != FACE_CATEGORY_COUNT:
        raise ValueError('Unexpected native Face category table.')
    output, menu = bytearray(data), bytearray(menu_data)
    groups = {old: new for new, old in enumerate(order)}
    for new, old in enumerate(order):
        target, source = menus[new]['offset'], menus[old]['offset']
        menu[target:target + 32] = menu_data[source:source + 32]
    # Entrance records retain their native category identity too, even
    # though the game's Entrance selector presents a flat list.
    for cat in ('0', '15'):
        for row in parse_catalog(data, None)[cat]:
            if row['subgroup'] not in groups:
                raise ValueError('Unknown Face category in the catalogue.')
            output[row['offset'] + 7] = groups[row['subgroup']]
    return bytes(output), bytes(menu)


def linked_heads(assets):
    """Pair the same physical head/occurrence, never its related variants."""
    return {cat: identities(assets.category(cat)) for cat in HEAD_CATEGORIES}


def synchronize_orders(rows, orders, heads, active, *, moved=None, anchor=None, after=False):
    """Mirror one moved head, or align shared heads for a category-order change.

    Single-head moves only remove/reinsert its exact counterpart. Other rows
    retain their relative order, even when the two lists were already different.
    Entrance-only entries have no counterpart and never move a Match variant.
    """
    other = 15 if active == 0 else 0
    result = {cat: list(order) for cat, order in orders.items()}
    lookup = {identity: i for i, identity in enumerate(heads[other])}
    if moved is None:
        # Bulk category ordering: retain Entrance-only rows in their slots.
        sequence = iter(lookup[heads[active][i]] for i in orders[active]
                        if heads[active][i] in lookup)
        shared = set(heads[active])
        result[other] = [next(sequence) if heads[other][i] in shared else i
                         for i in orders[other]]
    else:
        counterpart = lookup.get(heads[active][moved])
        if counterpart is not None:
            remaining = [i for i in orders[other] if i != counterpart]
            target = lookup.get(heads[active][anchor]) if anchor is not None else None
            if target is None:
                position = orders[active].index(moved)
                # For an unpaired drop target or a category transfer, use the
                # nearest exact shared neighbour at the new insertion point.
                following = orders[active][position+1:]
                preceding = reversed(orders[active][:position])
                target = next((lookup[heads[active][i]] for i in following
                               if heads[active][i] in lookup), None)
                after = False
                if target is None:
                    target = next((lookup[heads[active][i]] for i in preceding
                                   if heads[active][i] in lookup), None)
                    after = True
            if target is not None and target != counterpart:
                remaining.insert(remaining.index(target) + int(after), counterpart)
                result[other] = remaining
    for cat in HEAD_CATEGORIES:
        validate_order(rows[cat], result[cat])
    return result
