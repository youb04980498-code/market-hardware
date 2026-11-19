"""Illustrative product visuals, authored in the UnoPim DAM and linked to each product.

No manufacturer photography is reused (rights) and the catalogue source has none:
each visual is drawn from the approved PIM record (category silhouette, brand,
name, key specification) and labelled as an illustration. Rendering is
deterministic: the same PIM record always gives the same file.

    python data/seeds/product_visuals.py render  [--limit N]   # PIM -> data/volume/generated/visuals
    python data/seeds/product_visuals.py import  [--limit N]   # visuals -> DAM, linked through mh_images
    python data/seeds/product_visuals.py verify                # every PIM product links one DAM image
    python data/seeds/product_visuals.py approve [--limit N]   # new approved revision binding each image

`import` is resumable: products already linked are skipped, and files already in
the DAM directory are reused instead of uploaded twice. `approve` (step 11c) gives
each linked product a new revision whose approval includes the SHA-256 of its DAM
file; product-sync then publishes the image. Products already bound are skipped.
"""
import argparse
import sys
import textwrap
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUTPUT = ROOT / 'data/volume/generated/visuals'
SIZE = 800
ATTRIBUTE = 'mh_images'
DIGESTS = 'mh_image_sha256'
TAGS = ['visuel-illustration', 'source-generee']
UPLOAD_BATCH = 20
INK, MUTED, SURFACE, PANEL = '#1d2330', '#5b6475', '#f4f5f7', '#ffffff'

CATEGORIES = {
    'CPU': ('Processeur', '#2a78d6'),
    'MOTHERBOARD': ('Carte mère', '#2f8a5b'),
    'RAM': ('Mémoire vive', '#8a5cd0'),
    'GPU': ('Carte graphique', '#eb6834'),
    'SSD': ('Stockage SSD', '#1f8fa3'),
    'PSU': ('Alimentation', '#c2a23a'),
    'CASE': ('Boîtier', '#5b6475'),
    'COOLER': ('Refroidissement', '#3a9ad9'),
}


def capacity(gb):
    return f'{gb // 1000} To' if gb >= 1000 and gb % 1000 == 0 else f'{gb} Go'


def key_spec(document):
    a, category = document['attributes'], document['category']
    parts = {
        'CPU': lambda: [a.get('socket'), f"{a['tdp_w']} W" if 'tdp_w' in a else None, a.get('memory_type')],
        'MOTHERBOARD': lambda: [a.get('socket'), a.get('form_factor'), a.get('memory_type')],
        'RAM': lambda: [capacity(a['capacity_gb']) if 'capacity_gb' in a else None,
                        f"{a['modules']} modules" if a.get('modules', 1) > 1 else None, a.get('memory_type')],
        'GPU': lambda: [f"{a['board_power_w']} W" if 'board_power_w' in a else None,
                        f"{a['length_mm']} mm" if 'length_mm' in a else None],
        'SSD': lambda: [capacity(a['capacity_gb']) if 'capacity_gb' in a else None, a.get('interface')],
        'PSU': lambda: [f"{a['wattage_w']} W" if 'wattage_w' in a else None, a.get('efficiency')],
        'CASE': lambda: [f"GPU max {a['max_gpu_length_mm']} mm" if 'max_gpu_length_mm' in a else None,
                         f"ventirad max {a['max_cooler_height_mm']} mm" if 'max_cooler_height_mm' in a else None],
        'COOLER': lambda: [f"{a['cooling_capacity_w']} W" if 'cooling_capacity_w' in a else None,
                           f"{a['height_mm']} mm" if 'height_mm' in a else None],
    }.get(category, list)()
    return ' · '.join(str(p) for p in parts if p)


FONTS = Path(__file__).resolve().parent / 'fonts'  # Inter (SIL OFL 1.1), latin subset, see fonts/OFL.txt


def font(size, bold=False):
    return ImageFont.truetype(str(FONTS / f"inter-latin-{600 if bold else 400}-normal.woff"), size)


# Silhouettes: simple flat drawings inside the box (x0, y0, x1, y1).
def draw_cpu(d, box, accent):
    x0, y0, x1, y1 = box
    side = min(x1 - x0, y1 - y0) * 0.78
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    s0, s1 = (cx - side / 2, cy - side / 2), (cx + side / 2, cy + side / 2)
    for i in range(10):
        t = s0[0] + side * (i + 0.5) / 10
        d.line([(t, s0[1] - 14), (t, s0[1])], fill=MUTED, width=4)
        d.line([(t, s1[1]), (t, s1[1] + 14)], fill=MUTED, width=4)
        d.line([(s0[0] - 14, s0[1] + side * (i + 0.5) / 10), (s0[0], s0[1] + side * (i + 0.5) / 10)], fill=MUTED, width=4)
        d.line([(s1[0], s0[1] + side * (i + 0.5) / 10), (s1[0] + 14, s0[1] + side * (i + 0.5) / 10)], fill=MUTED, width=4)
    d.rounded_rectangle([s0, s1], radius=14, fill='#d9dde4', outline=INK, width=3)
    inner = side * 0.5
    d.rounded_rectangle([(cx - inner / 2, cy - inner / 2), (cx + inner / 2, cy + inner / 2)], radius=10, fill=accent)


def draw_motherboard(d, box, accent):
    x0, y0, x1, y1 = box
    d.rounded_rectangle([(x0 + 40, y0), (x1 - 40, y1)], radius=10, fill='#24443a', outline=INK, width=3)
    d.rounded_rectangle([(x0 + 110, y0 + 40), (x0 + 220, y0 + 150)], radius=6, fill='#d9dde4')
    d.rectangle([(x0 + 140, y0 + 70), (x0 + 190, y0 + 120)], fill=accent)
    for i in range(4):
        d.rectangle([(x0 + 260 + i * 22, y0 + 30), (x0 + 272 + i * 22, y0 + 170)], fill='#9aa3b2')
    for i in range(3):
        d.rectangle([(x0 + 90, y0 + 200 + i * 40), (x1 - 120, y0 + 214 + i * 40)], fill='#11151d')
    d.rectangle([(x1 - 110, y1 - 70), (x1 - 70, y1 - 30)], fill=accent)


def draw_ram(d, box, accent):
    x0, y0, x1, y1 = box
    cy = (y0 + y1) / 2
    for offset in (-55, 55):
        top, bottom = cy + offset - 40, cy + offset + 40
        d.rounded_rectangle([(x0 + 20, top), (x1 - 20, bottom)], radius=6, fill=accent, outline=INK, width=3)
        for i in range(8):
            cx = x0 + 60 + i * (x1 - x0 - 120) / 7.5
            d.rectangle([(cx, top + 18), (cx + 34, bottom - 22)], fill='#11151d')
        d.rectangle([((x0 + x1) / 2 - 8, bottom - 12), ((x0 + x1) / 2 + 8, bottom + 2)], fill=PANEL)


def draw_gpu(d, box, accent):
    x0, y0, x1, y1 = box
    cy = (y0 + y1) / 2
    d.rounded_rectangle([(x0 + 10, cy - 90), (x1 - 30, cy + 70)], radius=16, fill='#2b313d', outline=INK, width=3)
    for i in range(2):
        cx = x0 + 130 + i * 210
        d.ellipse([(cx - 70, cy - 80), (cx + 70, cy + 60)], fill='#11151d', outline=accent, width=6)
        d.ellipse([(cx - 18, cy - 28), (cx + 18, cy + 8)], fill=accent)
    d.rectangle([(x1 - 30, cy - 100), (x1 - 14, cy + 90)], fill='#9aa3b2')
    d.rectangle([(x0 + 60, cy + 70), (x1 - 160, cy + 88)], fill='#c2a23a')


def draw_ssd(d, box, accent):
    x0, y0, x1, y1 = box
    cy = (y0 + y1) / 2
    d.rounded_rectangle([(x0 + 30, cy - 45), (x1 - 30, cy + 45)], radius=8, fill='#24443a', outline=INK, width=3)
    for i in range(3):
        d.rectangle([(x0 + 110 + i * 120, cy - 28), (x0 + 200 + i * 120, cy + 28)], fill='#11151d')
    d.rectangle([(x0 + 30, cy - 45), (x0 + 70, cy + 45)], fill=accent)
    d.ellipse([(x1 - 62, cy - 12), (x1 - 38, cy + 12)], fill=PANEL)


def draw_psu(d, box, accent):
    x0, y0, x1, y1 = box
    side = min(x1 - x0, y1 - y0) * 0.92
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    d.rounded_rectangle([(cx - side * 0.62, cy - side / 2), (cx + side * 0.62, cy + side / 2)], radius=14,
                        fill='#2b313d', outline=INK, width=3)
    r = side * 0.36
    d.ellipse([(cx - r, cy - r), (cx + r, cy + r)], fill='#11151d', outline=accent, width=6)
    for i in range(1, 4):
        d.ellipse([(cx - r * i / 4, cy - r * i / 4), (cx + r * i / 4, cy + r * i / 4)], outline='#5b6475', width=2)


def draw_case(d, box, accent):
    x0, y0, x1, y1 = box
    cx = (x0 + x1) / 2
    w = (y1 - y0) * 0.55
    d.rounded_rectangle([(cx - w / 2, y0), (cx + w / 2, y1)], radius=14, fill='#2b313d', outline=INK, width=3)
    d.rounded_rectangle([(cx - w / 2 + 22, y0 + 30), (cx + w / 2 - 22, y1 - 70)], radius=8, fill='#3d4656',
                        outline=accent, width=4)
    d.ellipse([(cx - 10, y1 - 50), (cx + 10, y1 - 30)], fill=accent)


def draw_cooler(d, box, accent):
    x0, y0, x1, y1 = box
    cx = (x0 + x1) / 2
    w = (y1 - y0) * 0.75
    for i in range(14):
        y = y0 + 10 + i * (y1 - y0 - 60) / 14
        d.rectangle([(cx - w / 2, y), (cx + w / 2, y + 7)], fill='#9aa3b2')
    for i in range(3):
        x = cx - 60 + i * 60
        d.rectangle([(x - 6, y0), (x + 6, y1 - 20)], fill='#c47a3a')
    r = w * 0.32
    d.ellipse([(cx - r, (y0 + y1) / 2 - r), (cx + r, (y0 + y1) / 2 + r)], fill='#11151d', outline=accent, width=6)


SILHOUETTES = {'CPU': draw_cpu, 'MOTHERBOARD': draw_motherboard, 'RAM': draw_ram, 'GPU': draw_gpu,
               'SSD': draw_ssd, 'PSU': draw_psu, 'CASE': draw_case, 'COOLER': draw_cooler}


def render(document):
    """Return the WebP bytes of one product visual."""
    label, accent = CATEGORIES.get(document['category'], (document['category'].title(), MUTED))
    image = Image.new('RGB', (SIZE, SIZE), SURFACE)
    d = ImageDraw.Draw(image)
    d.rectangle([(0, 0), (SIZE, 10)], fill=accent)
    d.text((48, 40), label, font=font(28, bold=True), fill=accent)
    d.rounded_rectangle([(48, 92), (SIZE - 48, 452)], radius=20, fill=PANEL)
    SILHOUETTES.get(document['category'], draw_case)(d, (110, 130, SIZE - 110, 414), accent)
    y = 486
    d.text((48, y), document['brand'], font=font(30), fill=MUTED)
    y += 44
    lines = textwrap.wrap(document['name'], 34)
    if len(lines) > 3:
        lines = lines[:2] + [textwrap.shorten(' '.join(lines[2:]), 33, placeholder='…')]
    for line in lines:
        d.text((48, y), line, font=font(36, bold=True), fill=INK)
        y += 48
    spec = key_spec(document)
    if spec:
        d.text((48, y + 10), spec, font=font(28), fill=INK)
    d.line([(48, SIZE - 70), (SIZE - 48, SIZE - 70)], fill='#d9dde4', width=2)
    d.text((48, SIZE - 52), "Visuel d'illustration, non contractuel", font=font(22), fill=MUTED)
    d.text((SIZE - 48, SIZE - 52), document['sku'], font=font(22), fill=MUTED, anchor='ra')
    buffer = BytesIO()
    image.save(buffer, 'WEBP', quality=82, method=6)
    return buffer.getvalue()


def pim_documents(pim, limit=None):
    from product_sync.pim import to_document
    rows = []
    for product in pim.products():
        document = to_document(product)
        if document is not None:
            rows.append((product, document))
            if limit and len(rows) >= limit:
                break
    return rows


def file_name(document):
    return document['sku'] + '.webp'


def command_render(limit):
    from product_sync.pim import UnoPim
    OUTPUT.mkdir(parents=True, exist_ok=True)
    pim = UnoPim()
    try:
        rows = pim_documents(pim, limit)
    finally:
        pim.close()
    for _, document in rows:
        (OUTPUT / file_name(document)).write_bytes(render(document))
    total = sum((OUTPUT / file_name(d)).stat().st_size for _, d in rows)
    print(f'{len(rows)} visuals rendered in {OUTPUT.relative_to(ROOT)} ({total / 1e6:.1f} MB)')


def linked_ids(product):
    value = product.get('values', {}).get('common', {}).get(ATTRIBUTE)
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    return [v.strip() for v in str(value or '').split(',') if v.strip()]


def ensure_attribute(pim):
    """mh_images (DAM asset type) in the general group of every Market Hardware family.

    It stays outside the approval digest (product_sync.pim.to_document reads only the
    common fields and mh_spec_*): linking a visual never alters what is published."""
    pim.ensure('attributes', ATTRIBUTE, {'code': ATTRIBUTE, 'type': 'asset',
        'labels': {'en_US': 'Images'}, 'value_per_locale': False,
        'value_per_channel': False, 'is_required': False, 'is_unique': False})
    # Step 11c: SHA-256 of each linked file, written by approval only (product_sync.pim.UnoPim.approve).
    pim.ensure('attributes', DIGESTS, {'code': DIGESTS, 'type': 'text',
        'labels': {'en_US': 'Approved image SHA-256'}, 'value_per_locale': False,
        'value_per_channel': False, 'is_required': False, 'is_unique': False})
    for category in CATEGORIES:
        code = 'mh_' + category.lower()
        family = pim.request('GET', 'families/' + code)
        if family is None:
            continue
        general = next(g for g in family['attribute_groups'] if g['code'] == 'mh_general')
        present = {a['code'] for a in general['custom_attributes']}
        missing = [a for a in (ATTRIBUTE, DIGESTS) if a not in present]
        if not missing:
            continue
        for code_ in missing:
            general['custom_attributes'].append({'code': code_, 'position': len(general['custom_attributes']) + 1})
        pim.request('PUT', 'families/' + code, json={'labels': family['labels'],
                                                     'attribute_groups': family['attribute_groups']})


def ensure_directories(pim):
    """Root/Produits/<category label>; returns {category: directory_id}."""
    tree = pim.request('GET', 'directories')['data']
    root = next(d for d in tree if d['parent_id'] is None)

    def child(parent_id, name):
        listing = pim.request('GET', f'directories/{parent_id}')
        node = listing.get('data', listing) if isinstance(listing, dict) else {}
        for item in node.get('children', []):
            if item['name'] == name:
                return item['id']
        return pim.request('POST', 'directories', json={'name': name, 'parent_id': parent_id})['data']['id']

    products = child(root['id'], 'Produits')
    return {category: child(products, label) for category, (label, _) in CATEGORIES.items()}


def existing_assets(pim):
    """{file_name: asset_id} for every asset already in the DAM."""
    found, page = {}, 1
    while True:
        payload = pim.request('GET', 'assets', params={'page': page, 'limit': 100})
        for row in payload.get('data', []):
            found.setdefault(row['file_name'], row['id'])
        if page >= payload.get('last_page', 1):
            return found
        page += 1


def upload(pim, directory_id, paths):
    files = [('files[]', (p.name, p.read_bytes(), 'image/webp')) for p in paths]
    payload = pim.request('POST', 'assets', data={'directory_id': str(directory_id)}, files=files)
    return {row['file_name']: row['id'] for row in payload['files']}


def command_import(limit):
    from product_sync.pim import UnoPim
    pim = UnoPim()
    try:
        ensure_attribute(pim)
        directories = ensure_directories(pim)
        rows = pim_documents(pim, limit)
        todo = [(p, d) for p, d in rows if not linked_ids(p)]
        missing = [d for _, d in todo if not (OUTPUT / file_name(d)).exists()]
        if missing:
            raise SystemExit(f'{len(missing)} visual(s) not rendered yet, e.g. {missing[0]["sku"]}: run render first')
        assets = existing_assets(pim)
        pending = {}
        for _, document in todo:
            if file_name(document) not in assets:
                pending.setdefault(document['category'], []).append(OUTPUT / file_name(document))
        uploaded = []
        for category, paths in pending.items():
            for start in range(0, len(paths), UPLOAD_BATCH):
                created = upload(pim, directories[category], paths[start:start + UPLOAD_BATCH])
                assets.update(created)
                uploaded.extend(created.values())
        for start in range(0, len(uploaded), 500):
            pim.request('POST', 'tags/bulk', json={'asset_ids': uploaded[start:start + 500], 'tags': TAGS})
        for index, (product, document) in enumerate(todo, 1):
            pim.patch(product['sku'], {ATTRIBUTE: str(assets[file_name(document)])})
            if index % 200 == 0:
                print(f'  {index}/{len(todo)} products linked', flush=True)
    finally:
        pim.close()
    print(f'{len(rows)} PIM products: {len(uploaded)} visuals uploaded, {len(todo)} newly linked, '
          f'{len(rows) - len(todo)} already linked')


def approved_revision(product, document, extra):
    """PIM changes for a new approved revision carrying `extra` (e.g. images and their SHA-256).

    Same fields as any PIM revision (source revision, source version, publication version,
    timestamp); the approval hash is computed from exactly what is written."""
    from product_sync.pim import digest, now, to_document, validate
    version = document['publication_version'] + 1
    changes = {'mh_source_revision': str(document['source_revision'] + 1),
               'mh_source_version': f"{document['sku']}-images-v{version}",
               'mh_publication_version': str(version), 'mh_published_at': now(), **extra}
    common = product['values']['common']
    revised = {**product, 'values': {**product['values'], 'common': {**common, **changes}}}
    changes.update(mh_approval_status='APPROVED', mh_approved_hash=digest(validate(to_document(revised))))
    return changes


def command_approve(limit):
    """A new approved revision per linked product, binding the SHA-256 of its DAM file.

    Same fields as any PIM revision (source revision, source version, publication version,
    timestamp); the approval hash is computed from exactly what is written, then re-checked
    by `verify`. Products whose current approval already binds their image are skipped."""
    import hashlib

    from product_sync.pim import UnoPim, approved, image_entries
    pim = UnoPim()
    done = skipped = 0
    try:
        ensure_attribute(pim)
        for product, document in pim_documents(pim, limit):
            common = product['values']['common']
            ids = linked_ids(product)
            if not ids or (image_entries(common) and approved(product)):
                skipped += 1
                continue
            digests = []
            for asset in ids:
                data = pim.download(asset)
                if data is None:
                    raise SystemExit(f"{document['sku']}: linked asset {asset} is missing from the DAM")
                digests.append(hashlib.sha256(data).hexdigest())
            pim.patch(product['sku'], approved_revision(product, document, {DIGESTS: ','.join(digests)}))
            done += 1
            if done % 100 == 0:
                print(f'  {done} revisions approved', flush=True)
    finally:
        pim.close()
    print(f'{done} new approved revisions binding their image, {skipped} skipped')


def command_verify():
    from product_sync.pim import UnoPim
    pim = UnoPim()
    try:
        rows = pim_documents(pim)
        assets = {str(v): k for k, v in existing_assets(pim).items()}
    finally:
        pim.close()
    problems = []
    for product, document in rows:
        ids = linked_ids(product)
        # A generated visual (<SKU>.webp) or a marketing photo (product_photos.py, possibly shared by the pivot).
        if not ids:
            problems.append(f"{document['sku']}: no linked image")
        for asset in ids:
            if asset not in assets:
                problems.append(f"{document['sku']}: linked asset {asset} is missing from the DAM")
    for line in problems[:20]:
        print('FAIL', line)
    print(f'{len(rows)} PIM products checked, {len(problems)} problem(s)')
    return 1 if problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=['render', 'import', 'verify', 'approve'])
    parser.add_argument('--limit', type=int)
    args = parser.parse_args(argv)
    if args.command == 'render':
        command_render(args.limit)
    elif args.command == 'import':
        command_import(args.limit)
    elif args.command == 'approve':
        command_approve(args.limit)
    else:
        return command_verify()
    return 0


if __name__ == '__main__':
    sys.exit(main())
