"""Real product photos, dropped by marketing and routed to each product through the UnoPim DAM.

The marketing drop folder is the single entry point (`depot-photos/` by default):
- `<SKU>.jpg|jpeg|png|webp` (extra views: `<SKU>_2.jpg`, ...): the file name identifies the product;
- `redirections.csv` (pivot, `sku;image`): gives a product the photo of another product
  (`image` is another SKU, or a file name of the drop), without storing the file twice in the DAM.
`ingest` normalises each photo (WebP, at most 1200 px), files it in DAM `Root/Marketing/<category>`,
links it to the product (mh_images) and records a new approved revision binding its SHA-256, so
product-sync publishes it like any approved change. Processed files move to `traites/<timestamp>/`;
refused ones to `rejets/` with a `.erreur.txt` reason. `--watch` polls the folder.

Demo library: real photographs found through Openverse (Flickr, Wikimedia...), under Creative Commons or
free licences. `fetch` keeps the originals in `.local/photo-library` (not committed); `data/photo-library`
holds the same selection as WebP (at most 1200 px) for fresh clones, authors listed in its `credits.csv`.

    python data/seeds/product_photos.py fetch  [--source commons|openverse] [--per-category 200]
    python data/seeds/product_photos.py stage                        # library -> drop folder + pivot
    python data/seeds/product_photos.py ingest [--watch] [--depot DIR]
"""
import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path

import httpx
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'data/seeds'))
from product_visuals import (
    ATTRIBUTE,
    CATEGORIES,
    DIGESTS,
    approved_revision,
    ensure_attribute,
    linked_ids,
    pim_documents,
)

# The full-size library of the machine that ran `fetch`; otherwise the WebP copy shipped in the repository,
# so a fresh clone shows the same photos.
LIBRARY = (ROOT / '.local/photo-library' if (ROOT / '.local/photo-library/index.json').exists()
           else ROOT / 'data/photo-library')
DEPOT = ROOT / 'depot-photos'
PIVOT = 'redirections.csv'
EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
NAME = re.compile(r'^(?P<sku>[A-Z0-9][A-Z0-9-]*?)(?:_(?P<view>\d{1,2}))?$')
MAX_SIDE = 1200
TAGS = ['photo-reelle', 'depot-marketing']
UPLOAD_BATCH = 20

OPENVERSE = 'https://api.openverse.org/v1/images/'
USER_AGENT = 'MarketHardwareCourseworkSeed/1.0 (local student project; low request rate)'
QUERIES = {
    'CPU': ['Ryzen', 'Core i7', 'Core i5', 'Core i9', 'Core i3', 'Xeon', 'Pentium', 'Athlon', 'Celeron', 'Opteron',
            'Phenom', 'EPYC', 'Threadripper', 'CPU', 'processor', 'Prozessor'],
    'MOTHERBOARD': ['motherboard', 'mainboard', 'Hauptplatine', 'carte mère', 'mother board', 'placa base'],
    'RAM': ['DDR4', 'DDR3', 'DDR5', 'DDR2', 'DIMM', 'SDRAM', 'RAM module', 'memory module', 'Arbeitsspeicher',
            'SO-DIMM', 'RAM'],
    'GPU': ['GeForce', 'Radeon', 'graphics card', 'video card', 'Grafikkarte', 'RTX', 'GTX', 'Quadro', 'GPU'],
    'SSD': ['SSD', 'solid-state drive', 'solid state drive', 'NVMe', 'M.2', 'mSATA'],
    'PSU': ['power supply', 'Netzteil', 'PSU', 'ATX power'],
    'CASE': ['computer case', 'PC case', 'PC-Gehäuse', 'Computergehäuse', 'gaming PC', 'desktop PC', 'PC tower',
             'computer tower', 'Midi-Tower', 'mini-ITX', 'PC build', 'desktop computer', 'Fractal Design', 'NZXT',
             'Lian Li', 'Cooler Master', 'Corsair case', 'Thermaltake', 'Antec', 'be quiet', 'Phanteks', 'SilverStone'],
    'COOLER': ['CPU cooler', 'heatsink', 'heat sink', 'Noctua', 'CPU fan', 'Kühler', 'water cooling',
               'Wasserkühlung', 'liquid cooling', 'cooler'],
}
REJECT = re.compile(r'diagram|logo|chart|screenshot|\bmap\b|\bdie\b|wafer|schematic|icon|graph|plot|benchmark|'
                    r'xray|x-ray|microscope|signature|poster|meme|cartoon|drawing|render|fail|broken|burn|poly@|\bDIC\b|'
                    # product photos only: no modding, shows, contests, art or toys
                    r'mod\b|modd|casemod|gamescom|cebit|computex|meisterschaft|championship|contest|competition|'
                    r'exhibit|expo\b|\bfair\b|messe|convention|festival|party|lan[- ]?party|museum|sculpture|\bart\b|'
                    r'artwork|cosplay|lego|\btoy|miniature|model boat|cake|costume|wedding|graffiti|'
                    r'\d+x(?:Ext|DIC|Obj)',
                    re.IGNORECASE)

# The photo title must name the product type (search engines also match descriptions: cats, castles...).
KEYWORDS = {
    'CPU': r'ryzen|core ?i[3579]|xeon|pentium|athlon|celeron|opteron|phenom|epyc|threadripper|\bcpus?\b|'
           r'processor|prozessor|processeur|procesador|microprocessor',
    'MOTHERBOARD': r'motherboard|mainboard|mother board|carte m[eè]re|hauptplatine|placa (?:base|madre)|'
                   r'\b(?:micro-?)?atx board|mini-itx board',
    'RAM': r'\bddr\d?\b|ddr[2-5]|\bs?o?-?dimms?\b|sdram|\brams?\b|memory module|arbeitsspeicher|'
           r'speichermodul|barrette',
    'GPU': r'geforce|radeon|graphics card|video card|grafikkarte|carte graphique|\bgpus?\b|\brtx ?\d|\bgtx ?\d|'
           r'quadro|tarjeta gr[aá]fica|videokaart',
    'SSD': r'\bssds?\b|solid[- ]state|\bnvme\b|\bm\.2\b|msata',
    'PSU': r'power supply|\bpsus?\b|netzteil|alimentation|fuente de alimentaci[oó]n|atx power',
    'CASE': r'computer ?case|\bpc[- ]case|(?:pc|computer|rechner)-?geh[aä]use|fractal design|\bnzxt\b|lian ?li|'
            r'phanteks|silverstone|thermaltake|\bantec\b|be quiet|\bpc[- ]tower|computer tower|'
            r'desktop pc|gaming pc|midi-?tower|big-?tower|mini-?itx|pc build|desktop computer|bo[iî]tier (?:pc|ordinateur)',
    'COOLER': r'cooler|heat ?sink|noctua|cpu fan|k[uü]hler|water ?cooling|watercooling|wasserk[uü]hlung|'
              r'liquid cooling|ventirad|radiator fan',
}
RELEVANT = {category: re.compile(pattern, re.IGNORECASE) for category, pattern in KEYWORDS.items()}


def relevant(category, title):
    return bool(RELEVANT[category].search(title))


class QuotaExhausted(RuntimeError):
    pass


# ---------------------------------------------------------------- photo library (demo data, Openverse)
class Openverse:
    """Anonymous Openverse client: sequential, paced for the anonymous burst limit; stops on quota."""

    max_pages = 12

    def __init__(self, pause=3.5):
        self.http = httpx.Client(headers={'User-Agent': USER_AGENT}, timeout=60, follow_redirects=True)
        self.pause = pause

    def search(self, query, page=1):
        for attempt in range(5):  # transient upstream errors (5xx, timeouts) are retried, then skipped
            time.sleep(self.pause + 8 * attempt)
            try:
                response = self.http.get(OPENVERSE, params={'q': query, 'page': page, 'page_size': 20,
                                                            'category': 'photograph', 'mature': 'false'})
            except httpx.TransportError:
                continue
            if response.status_code < 500:
                break
        else:
            print(f'  skipped (Openverse unavailable): {query} page {page}', flush=True)
            return None, False  # unavailable: the cursor is not advanced, a later run retries
        if response.status_code == 429:
            raise QuotaExhausted('Openverse anonymous quota reached; run fetch again later (resumable)')
        if response.status_code in (400, 401):  # past the last anonymous page
            return [], False
        response.raise_for_status()
        payload = response.json()
        photos = [photo for photo in map(candidate, payload.get('results', [])) if photo]
        return photos, page < payload.get('page_count', 0)

    def download(self, photo):
        """Original file from its host first (outside the API quota), Openverse thumbnail otherwise."""
        for url in (photo['url'], photo['thumbnail']):
            if not url:
                continue
            try:
                response = self.http.get(url)
            except httpx.HTTPError:
                continue
            if response.status_code == 200 and response.headers.get('content-type', '').startswith('image/'):
                return response.content
        return None


class Commons:
    """Wikimedia Commons client. Wikimedia's robot policy requires a contact in the User-Agent: it is
    read from PHOTO_CONTACT_EMAIL in the local .env (never committed, never printed)."""

    API = 'https://commons.wikimedia.org/w/api.php'
    max_pages = 10

    def __init__(self, pause=1.0):
        from dotenv import dotenv_values
        contact = dotenv_values(ROOT / '.env').get('PHOTO_CONTACT_EMAIL')
        if not contact:
            raise SystemExit('Wikimedia needs PHOTO_CONTACT_EMAIL in .env (robot policy); or use --source openverse')
        self.http = httpx.Client(headers={'User-Agent': f'MarketHardwareCourseworkSeed/1.0 ({contact})'},
                                 timeout=60, follow_redirects=True)
        self.pause = pause

    def get(self, url, params=None):
        for attempt in range(5):
            time.sleep(self.pause + 5 * attempt)
            try:
                response = self.http.get(url, params=params)
            except httpx.TransportError:
                continue
            if response.status_code == 429:
                time.sleep(int(response.headers.get('retry-after') or 0) or 20)
                continue
            if response.status_code < 500:
                return response
        return None

    def search(self, query, page=1):
        response = self.get(self.API, {
            'action': 'query', 'format': 'json', 'generator': 'search', 'gsrnamespace': 6,
            'gsrsearch': f'intitle:"{query}" filetype:bitmap', 'gsrlimit': 50, 'gsroffset': (page - 1) * 50,
            'prop': 'imageinfo', 'iiprop': 'url|size|mime|extmetadata', 'iiurlwidth': 1024,
            'iiextmetadatafilter': 'Artist|LicenseShortName'})
        if response is None or response.status_code != 200:
            print(f'  skipped (Wikimedia unavailable): {query} page {page}', flush=True)
            return None, False
        payload = response.json()
        pages = sorted(payload.get('query', {}).get('pages', {}).values(), key=lambda p: p.get('index', 0))
        return [photo for photo in map(commons_candidate, pages) if photo], 'continue' in payload

    def download(self, photo):
        response = self.get(photo['url'])
        ok = response is not None and response.status_code == 200
        return response.content if ok and response.headers.get('content-type', '').startswith('image/') else None


def commons_candidate(page):
    info = (page.get('imageinfo') or [{}])[0]
    title = re.sub(r'^File:|\.[A-Za-z]+$', '', page.get('title', ''))
    width, height = info.get('width') or 0, info.get('height') or 0
    if info.get('mime') not in ('image/jpeg', 'image/png') or REJECT.search(title) or not info.get('thumburl'):
        return None
    if width < 600 or height < 400 or not 0.5 <= width / height <= 2.2:
        return None
    meta = info.get('extmetadata', {})
    author = re.sub(r'<[^>]+>', '', meta.get('Artist', {}).get('value', '')).strip()
    return {'id': f"commons:{page.get('pageid')}", 'title': title[:120], 'url': info['thumburl'], 'thumbnail': None,
            'author': author[:120] or 'unknown', 'license': meta.get('LicenseShortName', {}).get('value', ''),
            'page': info.get('descriptionurl') or '', 'source': 'wikimedia'}

def candidate(result):
    """Keep real photographs of usable size and shape; drop diagrams, memes and damaged parts."""
    title = result.get('title') or ''
    width, height = result.get('width') or 0, result.get('height') or 0
    if REJECT.search(title) or (result.get('filetype') or 'jpg').lower() not in ('jpg', 'jpeg', 'png'):
        return None
    if width < 600 or height < 400 or not 0.5 <= width / height <= 2.2:
        return None
    return {'id': result['id'], 'title': title[:120], 'url': result.get('url'), 'thumbnail': result.get('thumbnail'),
            'author': (result.get('creator') or 'unknown')[:120],
            'license': f"CC {(result.get('license') or '').upper()} {result.get('license_version') or ''}".strip(),
            'page': result.get('foreign_landing_url') or '', 'source': result.get('source') or ''}


def model_token(name):
    """Most specific token of a model name ('Ryzen 7 7800X3D' -> '7800X3D')."""
    tokens = [t for t in re.findall(r'[A-Za-z0-9]+', name) if any(c.isdigit() for c in t)]
    return max(tokens, key=len) if tokens else None


def command_fetch(per_category, source='commons'):
    from product_sync.pim import UnoPim
    client = Commons() if source == 'commons' else Openverse()
    LIBRARY.mkdir(parents=True, exist_ok=True)
    index_path = LIBRARY / 'index.json'
    index = (json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists()
             else {'pool': {}, 'models': {}, 'cursor': {}, 'tried_models': []})
    seen = ({p['id'] for ps in index['pool'].values() for p in ps} | {p['id'] for p in index['models'].values()}
            | set(index.get('excluded', [])))
    digests = {p.get('sha256') for ps in index['pool'].values() for p in ps}

    def save(photo, path):
        data = client.download(photo)
        if data is None:
            return None
        sha = hashlib.sha256(data).hexdigest()
        if sha in digests:  # same picture published twice under different ids
            return None
        try:
            with Image.open(BytesIO(data)) as image:
                image.verify()
        except (OSError, ValueError, Image.DecompressionBombError):
            return None
        path.write_bytes(data)
        digests.add(sha)
        return {**photo, 'sha256': sha, 'file': path.relative_to(LIBRARY).as_posix()}

    def persist():
        index_path.write_text(json.dumps(index, indent=1), encoding='utf-8')

    try:
        pim = UnoPim()
        try:
            models = [d for _, d in pim_documents(pim) if d['sku'].startswith('MH-')]
        finally:
            pim.close()
        for document in models:  # exact model photo when one is published under a free licence
            token = model_token(document['name'])
            if f"{source}:{document['sku']}" in index['tried_models'] or not token:
                continue
            photos, _ = client.search(f"{document['brand']} {document['name']}")
            if photos is None:
                continue
            index['tried_models'].append(f"{source}:{document['sku']}")
            for photo in photos:
                if token.lower() in photo['title'].lower() and photo['id'] not in seen:
                    folder = LIBRARY / 'models'
                    folder.mkdir(exist_ok=True)
                    saved = save(photo, folder / (document['sku'] + '.jpg'))
                    if saved:
                        index['models'][document['sku']] = saved
                        seen.add(photo['id'])
                        print(f"  model photo {document['sku']}: {photo['title']}", flush=True)
                        break
            persist()
        # Smallest pools first: the anonymous daily quota goes where photos are missing.
        for category, queries in sorted(QUERIES.items(), key=lambda kv: len(index['pool'].get(kv[0], []))):
            pool = index['pool'].setdefault(category, [])
            folder = LIBRARY / category
            folder.mkdir(exist_ok=True)
            for query in queries:
                while len(pool) < per_category:
                    key = f'{source}:{query}'
                    page = index['cursor'].get(key, 0) + 1
                    if page > client.max_pages:
                        break
                    photos, more = client.search(query, page)
                    if photos is None:
                        break
                    index['cursor'][key] = page
                    for photo in photos:
                        if len(pool) >= per_category or photo['id'] in seen or not relevant(category, photo['title']):
                            continue
                        seen.add(photo['id'])
                        saved = save(photo, folder / (re.sub(r'[^A-Za-z0-9-]', '-', photo['id']) + '.jpg'))
                        if saved:
                            pool.append(saved)
                    persist()
                    if not more:
                        index['cursor'][key] = 99
                        break
            print(f'{category}: {len(pool)} distinct photos', flush=True)
    except QuotaExhausted as exc:
        print(str(exc), flush=True)
    finally:
        persist()
        write_credits(index)
    sizes = {c: len(ps) for c, ps in index['pool'].items()}
    print(f"library: {sizes}, {len(index['models'])} exact model photos, in {LIBRARY.relative_to(ROOT)}")


def write_credits(index):
    with (LIBRARY / 'credits.csv').open('w', newline='', encoding='utf-8') as out:
        writer = csv.writer(out, delimiter=';')
        writer.writerow(['file', 'title', 'author', 'license', 'source'])
        for photo in [*index['models'].values(), *(p for ps in index['pool'].values() for p in ps)]:
            writer.writerow([photo['file'], photo['title'], photo['author'], photo['license'], photo['page']])

def command_sheet(category, size=150, columns=10, per_sheet=100):
    """Numbered contact sheets of a category pool for visual review (.local/photo-library/review/)."""
    from PIL import ImageDraw
    index = json.loads((LIBRARY / 'index.json').read_text(encoding='utf-8'))
    pool = index['pool'][category]
    folder = LIBRARY / 'review'
    folder.mkdir(exist_ok=True)
    sheets = []
    for start in range(0, len(pool), per_sheet):
        chunk = pool[start:start + per_sheet]
        rows = -(-len(chunk) // columns)
        sheet = Image.new('RGB', (columns * size, rows * size), 'white')
        draw = ImageDraw.Draw(sheet)
        for offset, photo in enumerate(chunk):
            x, y = offset % columns * size, offset // columns * size
            with Image.open(LIBRARY / photo['file']) as image:
                tile = image.convert('RGB')
                tile.thumbnail((size - 6, size - 6))
                sheet.paste(tile, (x + 3, y + 3))
            label = str(start + offset + 1)
            draw.rectangle((x + 3, y + 3, x + 12 + 8 * len(label), y + 22), fill='black')
            draw.text((x + 7, y + 6), label, fill='yellow')
        target = folder / f'{category}-{start // per_sheet + 1}.jpg'
        sheet.save(target, quality=82)
        sheets.append(str(target))
    print('\n'.join(sheets))


def command_exclude(category, items):
    """Remove reviewed-out photos (1-based numbers of the sheet) and never fetch them again."""
    index_path = LIBRARY / 'index.json'
    index = json.loads(index_path.read_text(encoding='utf-8'))
    pool = index['pool'][category]
    numbers = {int(n) for n in items.split(',') if n.strip()}
    excluded = index.setdefault('excluded', [])
    keep = []
    for number, photo in enumerate(pool, 1):
        if number in numbers:
            excluded.append(photo['id'])
            (LIBRARY / photo['file']).unlink(missing_ok=True)
        else:
            keep.append(photo)
    index['pool'][category] = keep
    index_path.write_text(json.dumps(index, indent=1), encoding='utf-8')
    print(f'{category}: {len(pool) - len(keep)} excluded, {len(keep)} kept')


def command_stage(depot):
    """Simulate the marketing drop: one file per product named by SKU, the rest through the pivot.

    Each category pool is spread so a photo is shared by as few products as possible; a product
    beyond the pool size is redirected to the product that owns the same photo. Products whose
    approved image is already that photo (same SHA-256 after normalisation) are left out, so a
    re-run only drops what actually changes."""
    from product_sync.pim import UnoPim
    index = json.loads((LIBRARY / 'index.json').read_text(encoding='utf-8'))
    pim = UnoPim()
    try:
        rows = pim_documents(pim)
    finally:
        pim.close()
    current = {d['sku']: (p['values']['common'].get(DIGESTS) or '') for p, d in rows}
    documents = [d for _, d in rows]
    shas = {}

    def sha(photo):
        if photo['file'] not in shas:
            shas[photo['file']] = hashlib.sha256(normalise((LIBRARY / photo['file']).read_bytes())).hexdigest()
        return shas[photo['file']]

    depot.mkdir(parents=True, exist_ok=True)
    files = redirects = unchanged = 0
    with (depot / PIVOT).open('w', newline='', encoding='utf-8') as out:
        writer = csv.writer(out, delimiter=';')
        writer.writerow(['sku', 'image'])
        for category in CATEGORIES:
            items = sorted((d for d in documents if d['category'] == category),
                           key=lambda d: (not d['sku'].startswith('MH-'), d['sku']))
            models = {m['file'] for m in index['models'].values()}
            pool = [p for p in index['pool'].get(category, []) if p['file'] not in models]
            owners, shared = [], 0
            for document in items:
                sku = document['sku']
                photo = index['models'].get(sku)
                if not photo and len(owners) < len(pool):
                    photo = pool[len(owners)]
                    owners.append((sku, photo))
                if photo:
                    if current.get(sku) == sha(photo):
                        unchanged += 1
                    else:
                        shutil.copyfile(LIBRARY / photo['file'], depot / (sku + Path(photo['file']).suffix))
                        files += 1
                elif owners:
                    owner, owner_photo = owners[shared % len(owners)]
                    shared += 1
                    if current.get(sku) == sha(owner_photo):
                        unchanged += 1
                    else:
                        writer.writerow([sku, owner])
                        redirects += 1
    print(f'{files} photos dropped in {depot}, {redirects} products redirected in {PIVOT}, '
          f'{unchanged} already showing their photo')

# ---------------------------------------------------------------- marketing drop -> DAM -> approval
def normalise(data):
    """Any accepted raster -> RGB WebP, longest side <= MAX_SIDE, EXIF orientation applied."""
    with Image.open(BytesIO(data)) as image:
        image = ImageOps.exif_transpose(image)
        if image.mode in ('RGBA', 'LA', 'P'):
            image = image.convert('RGBA')
            canvas = Image.new('RGB', image.size, '#ffffff')
            canvas.paste(image, mask=image.getchannel('A'))
            image = canvas
        image = image.convert('RGB')
        image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, 'WEBP', quality=84, method=6)
        return buffer.getvalue()


def parse_name(path):
    match = NAME.match(path.stem.upper())
    return (match['sku'], int(match['view'] or 1)) if match else (None, None)


def read_pivot(path):
    text = path.read_text(encoding='utf-8-sig')
    delimiter = ';' if text.count(';') >= text.count(',') else ','
    rows = []
    for row in csv.DictReader(text.splitlines(), delimiter=delimiter):
        sku, image = (row.get('sku') or '').strip().upper(), (row.get('image') or '').strip()
        if sku and image:
            rows.append((sku, image))
    return rows


def ensure_marketing_directories(pim):
    tree = pim.request('GET', 'directories')['data']
    root = next(d for d in tree if d['parent_id'] is None)

    def child(parent_id, name):
        listing = pim.request('GET', f'directories/{parent_id}')
        node = listing.get('data', listing) if isinstance(listing, dict) else {}
        for item in node.get('children', []):
            if item['name'] == name:
                return item['id']
        return pim.request('POST', 'directories', json={'name': name, 'parent_id': parent_id})['data']['id']

    marketing = child(root['id'], 'Marketing')
    return {category: child(marketing, label) for category, (label, _) in CATEGORIES.items()}


def approve_images(pim, product, document, ids, digests):
    """Link the images and record a new approved revision binding their SHA-256 (one PIM write)."""
    pim.patch(product['sku'], approved_revision(product, document, {
        ATTRIBUTE: ','.join(str(i) for i in ids), DIGESTS: ','.join(digests)}))


def reject(depot, path, reason):
    target = depot / 'rejets'
    target.mkdir(exist_ok=True)
    shutil.move(str(path), target / path.name)
    (target / (path.name + '.erreur.txt')).write_text(reason + '\n', encoding='utf-8')
    print(f'  REJET {path.name}: {reason}', flush=True)


def ingest_once(depot):
    from product_sync.pim import UnoPim
    files = sorted(p for p in depot.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS)
    pivot_path = depot / PIVOT
    pivot = read_pivot(pivot_path) if pivot_path.exists() else []
    if not files and not pivot:
        return 0
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    done_dir = depot / 'traites' / stamp
    pim = UnoPim()
    try:
        ensure_attribute(pim)
        directories = ensure_marketing_directories(pim)
        catalogue = {d['sku']: (p, d) for p, d in pim_documents(pim)}
        photos = {}  # sku -> [(view, file name, webp bytes)]
        for path in files:
            sku, view = parse_name(path)
            if sku not in catalogue:
                reject(depot, path, f'référence inconnue dans le PIM : {path.stem}')
                continue
            try:
                photos.setdefault(sku, []).append((view, path, normalise(path.read_bytes())))
            except (OSError, ValueError, Image.DecompressionBombError) as exc:  # unreadable or unsupported
                reject(depot, path, f'image illisible : {exc}')
        # Upload per category directory, batched; names carry the SHA so re-deposits never collide.
        linked = {}  # sku -> ([asset ids], [sha256])
        uploads = {}
        for sku, views in photos.items():
            for view, path, data in sorted(views, key=lambda v: v[0]):
                sha = hashlib.sha256(data).hexdigest()
                name = f"{sku}{'' if view == 1 else f'_{view}'}_{sha[:8]}.webp"
                uploads.setdefault(catalogue[sku][1]['category'], []).append((sku, name, sha, data))
        asset_ids = []
        for category, entries in uploads.items():
            for start in range(0, len(entries), UPLOAD_BATCH):
                batch = entries[start:start + UPLOAD_BATCH]
                payload = pim.request('POST', 'assets', data={'directory_id': str(directories[category])},
                                      files=[('files[]', (n, d, 'image/webp')) for _, n, _, d in batch])
                created = {row['file_name']: row['id'] for row in payload['files']}
                for sku, name, sha, _ in batch:
                    if name not in created:
                        raise RuntimeError(f'DAM did not return {name}')
                    ids, shas = linked.setdefault(sku, ([], []))
                    ids.append(created[name])
                    shas.append(sha)
                    asset_ids.append(created[name])
        for start in range(0, len(asset_ids), 500):
            pim.request('POST', 'tags/bulk', json={'asset_ids': asset_ids[start:start + 500], 'tags': TAGS})
        # Pivot: the target shares the source's DAM assets (a SKU, or a file of this drop).
        by_file = {path.name.lower(): sku for sku, views in photos.items() for _, path, _ in views}
        redirected = 0
        for target, image in pivot:
            source = by_file.get(image.lower(), image.upper())
            if target not in catalogue:
                print(f'  REJET pivot {target}: référence inconnue', flush=True)
                continue
            if source not in linked:
                product = catalogue.get(source, (None,))[0]
                ids = linked_ids(product) if product else []
                if not ids:
                    print(f'  REJET pivot {target}: aucune photo pour {image}', flush=True)
                    continue
                shas = []
                for asset in ids:
                    data = pim.download(asset)
                    if data is None:
                        raise RuntimeError(f'{source}: asset {asset} missing from the DAM')
                    shas.append(hashlib.sha256(data).hexdigest())
                linked[source] = (ids, shas)
            linked[target] = linked[source]
            redirected += 1
        for index, (sku, (ids, shas)) in enumerate(linked.items(), 1):
            product, document = catalogue[sku]
            approve_images(pim, product, document, ids, shas)
            if index % 200 == 0:
                print(f'  {index}/{len(linked)} products updated', flush=True)
    finally:
        pim.close()
    done_dir.mkdir(parents=True, exist_ok=True)
    for views in photos.values():
        for _, path, _ in views:
            shutil.move(str(path), done_dir / path.name)
    if pivot_path.exists():
        shutil.move(str(pivot_path), done_dir / PIVOT)
    print(f'{len(asset_ids)} photo(s) filed in the DAM, {redirected} redirection(s), '
          f'{len(linked)} product(s) approved with their photo; files moved to {done_dir.relative_to(depot)}')
    return len(linked)


def command_ingest(depot, watch, interval):
    depot.mkdir(parents=True, exist_ok=True)
    if not watch:
        ingest_once(depot)
        return
    print(f'Watching {depot} every {interval}s (Ctrl+C to stop)', flush=True)
    while True:
        try:
            ingest_once(depot)
        except (OSError, RuntimeError, httpx.HTTPError) as exc:  # keep watching; files stay for next pass
            print(f'  ERREUR {exc}', flush=True)
        time.sleep(interval)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=['fetch', 'stage', 'ingest', 'credits', 'sheet', 'exclude'])
    parser.add_argument('--category', choices=list(CATEGORIES))
    parser.add_argument('--items', default='', help='exclude: comma-separated numbers from the review sheet')
    parser.add_argument('--per-category', type=int, default=200)
    parser.add_argument('--source', choices=['commons', 'openverse'], default='commons')
    parser.add_argument('--depot', type=Path, default=DEPOT)
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--interval', type=int, default=30)
    args = parser.parse_args(argv)
    if args.command == 'fetch':
        command_fetch(args.per_category, args.source)
    elif args.command == 'stage':
        command_stage(args.depot)
    elif args.command == 'sheet':
        command_sheet(args.category)
    elif args.command == 'exclude':
        command_exclude(args.category, args.items)
    elif args.command == 'credits':
        write_credits(json.loads((LIBRARY / 'index.json').read_text(encoding='utf-8')))
    else:
        command_ingest(args.depot, args.watch, args.interval)
    return 0


if __name__ == '__main__':
    sys.exit(main())
