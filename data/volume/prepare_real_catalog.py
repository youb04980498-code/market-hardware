"""Build the curated real-product catalogue (data/volume/catalog_real.csv) from the Kaggle
"General Computer Hardware Dataset" (dilshaansandhu, prices scraped from amazon.ca, 2022-2023):
https://www.kaggle.com/datasets/dilshaansandhu/general-computer-hardware-dataset

Only products useful for a hardware shop selling in 2025-2026 are kept:
  * a known price (no estimated price),
  * a current platform (AM4, AM5, LGA1200, LGA1700, DDR4/DDR5, recent GPU generations),
  * every attribute required by the catalogue validator and the compatibility rules,
  * one row per manufacturer reference (MPN).
Attributes that the source does not provide are derived by explicit rules and listed in the
`derived` column, so the provenance of every value stays visible.

Usage: python data/volume/prepare_real_catalog.py <folder or archive.zip downloaded from Kaggle>
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'catalog_real.csv'
SOURCE = 'kaggle:dilshaansandhu/general-computer-hardware-dataset'
USD_TO_EUR = 0.92  # fixed conversion rate, documented in docs/volume-data.md

SOCKETS = {'AM4': 'AM4', 'AM5': 'AM5', '1200': 'LGA1200', '1700': 'LGA1700'}
FORMS = {'ATX': 'ATX', 'Micro-ATX': 'mATX', 'Mini-ITX': 'ITX', 'E-ATX': 'E-ATX'}
CASE_FORMS = {'E-ATX': ['E-ATX', 'ATX', 'mATX', 'ITX'], 'ATX': ['ATX', 'mATX', 'ITX'],
              'Micro-ATX': ['mATX', 'ITX'], 'Mini-ITX': ['ITX']}
RECENT_GPU = re.compile(r'RTX ?(?:20|30|40)\d0|GTX ?16\d0|RX ?(?:6|7)\d00|Arc ?A\d{3}', re.IGNORECASE)
BRANDS = {'asus': 'ASUS', 'samsung': 'Samsung', 'sapphire': 'Sapphire', 'phanteks': 'Phanteks', 'zotac': 'ZOTAC',
          'g. skill': 'G.Skill', 'g.skill': 'G.Skill', 'western digital': 'WD', 'team group': 'TeamGroup',
          'teamgroup': 'TeamGroup', 'raijintek': 'Raijintek', 'inno3d': 'INNO3D', 'silverstone': 'SilverStone',
          'fractal design': 'Fractal', 'gigabyte': 'Gigabyte', 'msi': 'MSI', 'evga': 'EVGA', 'asrock': 'ASRock'}
# Relative gaming performance (0-100) of GPU chips, used for the optional performance_score attribute.
GPU_SCORES = [('4090', 98), ('4080', 93), ('4070 Ti', 88), ('4070', 82), ('4060 Ti', 72), ('4060', 66),
              ('3090 Ti', 90), ('3090', 87), ('3080 Ti', 86), ('3080', 83), ('3070 Ti', 77), ('3070', 75),
              ('3060 Ti', 70), ('3060', 63), ('3050', 50), ('2080 Ti', 74), ('2080', 66), ('2070', 60),
              ('2060', 54), ('1660', 45), ('1650', 37), ('7900 XTX', 91), ('7900 XT', 87), ('7800', 80),
              ('7700', 75), ('7600', 64), ('6950', 86), ('6900', 84), ('6800', 80), ('6750', 72), ('6700', 70),
              ('6650', 62), ('6600', 60), ('6500', 40), ('6400', 33), ('A770', 60), ('A750', 56), ('A380', 32)]


def number(value: str | None) -> float | None:
    if value is None:
        return None
    match = re.search(r'\d+(?:[.,]\d+)?', str(value))
    return float(match.group().replace(',', '.')) if match else None


def brand(value: str) -> str:
    return BRANDS.get(value.strip().lower(), value.strip())


def with_detail(name: str, detail: str) -> str:
    return name if detail.lower().replace(' ', '') in name.lower().replace(' ', '') else f'{name} {detail}'


def read_tables(source: Path) -> dict[str, list[dict]]:
    tables = {}
    if source.suffix == '.zip':
        with zipfile.ZipFile(source) as archive:
            for member in archive.namelist():
                if member.endswith('.csv'):
                    text = archive.read(member).decode('utf-8-sig')
                    tables[Path(member).stem] = list(csv.DictReader(io.StringIO(text)))
    else:
        for path in source.glob('*.csv'):
            tables[path.stem] = list(csv.DictReader(path.open(encoding='utf-8-sig', newline='')))
    missing = {'CPUData', 'MotherboardData', 'RAMData', 'GPUData', 'SSDData', 'PSUData', 'CaseData', 'CPUCoolerData'} - set(tables)
    if missing:
        raise SystemExit('Missing Kaggle files: ' + ', '.join(sorted(missing)))
    return tables


def cpu(row):
    socket = SOCKETS.get(row['Socket'])
    if not socket:
        return None
    name = row['Name']
    derived = ['memory_type', 'performance_score']
    # The compatibility rule compares one memory type: LGA1700 supports DDR4 and DDR5,
    # 12th generation boards were mostly DDR4, 13th/14th generation boards mostly DDR5.
    if socket == 'LGA1700':
        memory = 'DDR4' if re.search(r'12\d{3}', name) else 'DDR5'
    else:
        memory = {'AM4': 'DDR4', 'AM5': 'DDR5', 'LGA1200': 'DDR4'}[socket]
    cores, turbo = number(row['Cores']) or 4, number(row['Turbo Clock']) or number(row['Base Clock']) or 3.5
    score = min(100, round(20 + cores * 2.2 + turbo * 7))
    return name, {'socket': socket, 'tdp_w': int(number(row['TDP']) or 65), 'memory_type': memory,
                  'integrated_gpu': row['Integrated GPU'] == 'True', 'performance_score': score}, derived


def motherboard(row):
    socket, form, memory = SOCKETS.get(row['Socket']), FORMS.get(row['Form Factor']), row['Memory Type']
    if not socket or not form or memory not in ('DDR4', 'DDR5'):
        return None
    derived = ['m2_slots', 'bios_generation']
    chipset = (row['Chipset'] or '').upper()
    m2 = 1 if form == 'ITX' or chipset.startswith(('A5', 'A6', 'H5', 'H6')) else 3 if chipset.startswith(('X', 'Z')) else 2
    capacity = number(row['Memory Capacity'])
    if not capacity:
        capacity = 64 if form == 'ITX' else 192 if memory == 'DDR5' else 128
        derived.append('max_memory_gb')
    sata = number(row['SATA'])
    if sata is None:
        sata = 4 if form != 'ITX' else 2
        derived.append('sata_ports')
    name = with_detail(row['Name'], chipset) if chipset else row['Name']
    return name, {'socket': socket, 'memory_type': memory, 'form_factor': form, 'max_memory_gb': int(capacity),
                  'm2_slots': m2, 'sata_ports': int(sata), 'bios_generation': 1}, derived


def ram(row):
    kind, _, speed = (row['Ram Type'] or '').partition('-')
    if kind not in ('DDR4', 'DDR5') or not number(row['Size']):
        return None
    capacity, sticks = int(number(row['Size'])), int(number(row['Sticks']) or 1)
    per = capacity // sticks if sticks else capacity
    detail = f'{capacity}GB ({sticks}x{per}GB) {kind}' + (f'-{speed}' if speed else '')
    return with_detail(row['Name'], detail), {'memory_type': kind, 'capacity_gb': capacity, 'modules': sticks}, []


def gpu(row):
    name = row['Name']
    if not RECENT_GPU.search(name) or not number(row['Length']):
        return None
    eight, six = int(number(row['8-Pin Connectors']) or 0), int(number(row['6-Pin Connectors']) or 0)
    tdp = int(number(row['TDP']) or 0)
    derived = []
    if not tdp:
        return None
    if re.search(r'RTX ?40\d0', name, re.IGNORECASE) and eight == 0 and six == 0:
        # RTX 40 cards use 12VHPWR; they ship with an 8-pin adapter (2 to 4 inputs by board power).
        eight = 2 if tdp <= 220 else 3 if tdp <= 320 else 4
        derived.append('power_connectors')
    score = next((s for chip, s in GPU_SCORES if re.search(re.escape(chip).replace('\\ ', ' ?'), name, re.IGNORECASE)), None)
    attrs = {'board_power_w': tdp, 'length_mm': int(number(row['Length'])),
             'power_connectors': ['8pin'] * eight + ['6pin'] * six}
    if score:
        attrs['performance_score'] = score
    if row['Vram']:
        name = with_detail(name, row['Vram'].replace(' ', ''))
    return name, attrs, derived


def ssd(row):
    capacity = number(row['Size'])
    if not capacity:
        return None
    interface = 'NVMe' if row['Protocol'] == 'NVM' else 'SATA'
    label = f'{int(capacity) // 1000}TB' if capacity >= 1000 and capacity % 1000 == 0 else f'{int(capacity)}GB'
    return with_detail(row['Name'], label), {'capacity_gb': int(capacity), 'interface': interface}, []


def psu(row):
    watts = number(row['Watt'])
    if not watts or not (row['Size'] or '').startswith(('ATX', 'SFX')) or watts < 400:
        return None
    rating = re.sub(r'\s+', ' ', (row['Efficiency Rating'] or '80 Plus').strip()).title().replace('80 Plus', '80PLUS')
    # PCIe 6+2 cables serve 8-pin and 6-pin inputs; count by wattage as most retail units do.
    pcie = 2 if watts <= 650 else 3 if watts <= 850 else 4 if watts <= 1000 else 6
    return (with_detail(row['Name'], f'{int(watts)}W'),
            {'wattage_w': int(watts), 'gpu_connectors': {'8pin': pcie, '6pin': pcie, '12vhpwr': 0}, 'efficiency': rating},
            ['gpu_connectors'])


def case(row):
    forms = CASE_FORMS.get(row['Motherboard'])
    gpu_length, cooler = number(row['Supported GPU Length']), number(row['Supported CPU Cooler Height'])
    if not forms or not gpu_length or not cooler:
        return None
    return row['Name'], {'motherboard_forms': forms, 'max_gpu_length_mm': int(gpu_length),
                         'max_cooler_height_mm': int(cooler)}, []


def cooler(row):
    sockets = sorted({SOCKETS[s.strip()] for s in (row['Supported Sockets'] or '').split(',') if s.strip() in SOCKETS})
    height = number(row['Height'])
    if not sockets or not height:
        return None
    name, capacity, derived = row['Name'], number(row['TDP']), []
    if not capacity:
        derived.append('cooling_capacity_w')
        radiator = re.search(r'\b(240|280|360|420)\b', name)
        if radiator or re.search(r'liquid|aio|kraken|water', name, re.IGNORECASE):
            capacity = {'240': 250, '280': 280, '360': 320, '420': 350}.get(radiator.group(1) if radiator else '', 250)
        else:
            capacity = 95 if height < 70 else 130 if height < 130 else 160 if height < 150 else 200 if height < 160 else 250
    return name, {'sockets': sockets, 'height_mm': round(height), 'cooling_capacity_w': int(capacity)}, derived


CATEGORIES = [('CPU', 'CPUData', cpu), ('MOTHERBOARD', 'MotherboardData', motherboard), ('RAM', 'RAMData', ram),
              ('GPU', 'GPUData', gpu), ('SSD', 'SSDData', ssd), ('PSU', 'PSUData', psu), ('CASE', 'CaseData', case),
              ('COOLER', 'CPUCoolerData', cooler)]


def main(argv=None) -> dict:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', type=Path, help='Kaggle archive.zip or the folder of its CSV files')
    parser.add_argument('--out', type=Path, default=OUTPUT)
    args = parser.parse_args(argv)
    tables = read_tables(args.source)
    rows, report = [], {}
    for category, table, convert in CATEGORIES:
        stats = {'source': len(tables[table]), 'no_price': 0, 'not_useful': 0, 'duplicate': 0, 'kept': 0}
        seen_mpn, seen_name = set(), set()
        for row in tables[table]:
            price = number(row.get('Price'))
            if not price or price <= 0:
                stats['no_price'] += 1
                continue
            converted = convert(row)
            if converted is None:
                stats['not_useful'] += 1
                continue
            name, attributes, derived = converted
            name = re.sub(r'\s+', ' ', name).strip()
            mpn = (row.get('MPN') or '').strip().upper()
            if (mpn and mpn in seen_mpn) or name.lower() in seen_name:
                stats['duplicate'] += 1
                continue
            seen_mpn.add(mpn)
            seen_name.add(name.lower())
            rows.append({'category': category, 'name': name[:180], 'brand': brand(row['Producer']), 'mpn': mpn,
                         'price_eur': f'{price * USD_TO_EUR:.2f}', 'attributes_json': json.dumps(attributes, sort_keys=True),
                         'derived': ';'.join(sorted(derived)), 'source': SOURCE})
            stats['kept'] += 1
        report[category] = stats
    rows.sort(key=lambda r: (r['category'], r['brand'].lower(), r['name'].lower(), r['mpn']))
    with args.out.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    width = max(len(c) for c in report)
    print(f"{'category':<{width}}  source  no_price  not_useful  duplicate  kept")
    for category, s in report.items():
        print(f"{category:<{width}}  {s['source']:>6}  {s['no_price']:>8}  {s['not_useful']:>10}  {s['duplicate']:>9}  {s['kept']:>4}")
    print(f"total kept: {len(rows)} -> {args.out}")
    return report


if __name__ == '__main__':
    sys.exit(main() and 0)
