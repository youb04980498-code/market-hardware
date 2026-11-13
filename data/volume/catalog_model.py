"""Deterministic hardware catalogue model for the volume dataset.

Every attribute respects the MongoDB validator (data/mongodb/schema/products.validator.json)
and the compatibility predicates of catalog_service.services.compatibility.valid_pair, which remain the
single source of truth for compatibility edges.
"""
from __future__ import annotations

import csv
import json
import random
import re
from dataclasses import dataclass
from pathlib import Path

PRODUCT_ID_START = 100001

# Number of generated products per category (sums to the default 1 500).
CATEGORY_SIZES = {
    'CPU': 120, 'MOTHERBOARD': 300, 'RAM': 285, 'GPU': 220,
    'SSD': 150, 'PSU': 150, 'CASE': 150, 'COOLER': 125,
}

# socket -> memory type accepted by CPUs of that platform in this synthetic model.
CPUS = [
    # name, socket, memory, tdp, score, igpu, price_eur
    ('AMD Ryzen 5 7600', 'AM5', 'DDR5', 65, 78, True, 189),
    ('AMD Ryzen 5 7600X', 'AM5', 'DDR5', 105, 80, True, 209),
    ('AMD Ryzen 5 8600G', 'AM5', 'DDR5', 65, 74, True, 199),
    ('AMD Ryzen 5 9600X', 'AM5', 'DDR5', 65, 84, True, 239),
    ('AMD Ryzen 7 7700', 'AM5', 'DDR5', 65, 88, True, 275),
    ('AMD Ryzen 7 7700X', 'AM5', 'DDR5', 105, 89, True, 289),
    ('AMD Ryzen 7 7800X3D', 'AM5', 'DDR5', 120, 95, True, 389),
    ('AMD Ryzen 7 8700G', 'AM5', 'DDR5', 65, 82, True, 279),
    ('AMD Ryzen 7 9700X', 'AM5', 'DDR5', 65, 92, True, 339),
    ('AMD Ryzen 7 9800X3D', 'AM5', 'DDR5', 120, 99, True, 499),
    ('AMD Ryzen 9 7900', 'AM5', 'DDR5', 65, 93, True, 379),
    ('AMD Ryzen 9 7900X', 'AM5', 'DDR5', 170, 95, True, 399),
    ('AMD Ryzen 9 7950X', 'AM5', 'DDR5', 170, 97, True, 529),
    ('AMD Ryzen 9 7950X3D', 'AM5', 'DDR5', 120, 98, True, 589),
    ('AMD Ryzen 9 9900X', 'AM5', 'DDR5', 120, 97, True, 469),
    ('AMD Ryzen 9 9950X', 'AM5', 'DDR5', 170, 99, True, 649),
    ('AMD Ryzen 9 9950X3D', 'AM5', 'DDR5', 170, 100, True, 729),
    ('AMD Ryzen 5 5500', 'AM4', 'DDR4', 65, 60, False, 89),
    ('AMD Ryzen 5 5600', 'AM4', 'DDR4', 65, 66, False, 119),
    ('AMD Ryzen 5 5600X', 'AM4', 'DDR4', 65, 67, False, 139),
    ('AMD Ryzen 5 5600G', 'AM4', 'DDR4', 65, 62, True, 129),
    ('AMD Ryzen 7 5700X', 'AM4', 'DDR4', 65, 72, False, 169),
    ('AMD Ryzen 7 5700X3D', 'AM4', 'DDR4', 105, 79, False, 219),
    ('AMD Ryzen 7 5800X3D', 'AM4', 'DDR4', 105, 81, False, 299),
    ('AMD Ryzen 9 5900X', 'AM4', 'DDR4', 105, 80, False, 279),
    ('AMD Ryzen 9 5950X', 'AM4', 'DDR4', 105, 83, False, 369),
    ('Intel Core i3-12100F', 'LGA1700', 'DDR4', 58, 55, False, 89),
    ('Intel Core i5-12400F', 'LGA1700', 'DDR4', 65, 65, False, 129),
    ('Intel Core i5-12600K', 'LGA1700', 'DDR4', 125, 72, True, 179),
    ('Intel Core i7-12700K', 'LGA1700', 'DDR4', 125, 78, True, 249),
    ('Intel Core i5-13400F', 'LGA1700', 'DDR5', 65, 70, False, 179),
    ('Intel Core i5-13600K', 'LGA1700', 'DDR5', 125, 81, True, 279),
    ('Intel Core i5-14400F', 'LGA1700', 'DDR5', 65, 73, False, 189),
    ('Intel Core i5-14600K', 'LGA1700', 'DDR5', 125, 83, True, 299),
    ('Intel Core i7-14700K', 'LGA1700', 'DDR5', 125, 90, True, 399),
    ('Intel Core i7-14700F', 'LGA1700', 'DDR5', 65, 87, False, 359),
    ('Intel Core i9-14900K', 'LGA1700', 'DDR5', 125, 95, True, 529),
    ('Intel Core i9-14900KS', 'LGA1700', 'DDR5', 150, 96, True, 649),
    ('Intel Core Ultra 5 225', 'LGA1851', 'DDR5', 65, 74, True, 229),
    ('Intel Core Ultra 5 245K', 'LGA1851', 'DDR5', 125, 83, True, 319),
    ('Intel Core Ultra 7 265K', 'LGA1851', 'DDR5', 125, 91, True, 409),
    ('Intel Core Ultra 7 265KF', 'LGA1851', 'DDR5', 125, 91, False, 389),
    ('Intel Core Ultra 9 285K', 'LGA1851', 'DDR5', 125, 96, True, 619),
]
CPU_PACKAGINGS = [('(Box)', 1.0), ('(Tray)', 0.95), ('(MPK)', 0.98)]

CHIPSETS = {
    'AM5': [('A620', 0.75), ('B650', 1.0), ('B650E', 1.25), ('B850', 1.15), ('X670E', 1.9), ('X870', 1.6), ('X870E', 2.1)],
    'AM4': [('A520', 0.6), ('B450', 0.65), ('B550', 0.85), ('X570', 1.3)],
    'LGA1700': [('H610', 0.6), ('B660', 0.85), ('B760', 0.9), ('Z690', 1.4), ('Z790', 1.6)],
    'LGA1851': [('B860', 1.1), ('Z890', 1.9)],
}
BOARD_LINES = {
    'ASUS': ['PRIME', 'TUF GAMING', 'ROG STRIX', 'ProArt'],
    'MSI': ['PRO', 'MAG', 'MPG', 'MEG'],
    'Gigabyte': ['UD', 'GAMING X', 'AORUS ELITE', 'AORUS MASTER'],
    'ASRock': ['Pro RS', 'Steel Legend', 'Phantom Gaming', 'Taichi'],
}
BOARD_FORMS = [('ATX', ''), ('mATX', 'M'), ('ITX', 'I'), ('E-ATX', ' E-ATX')]

RAM_KITS = [
    ('Corsair', 'Vengeance'), ('Corsair', 'Vengeance RGB'), ('Kingston', 'FURY Beast'),
    ('Kingston', 'FURY Renegade'), ('G.Skill', 'Trident Z5 RGB'), ('G.Skill', 'Ripjaws S5'),
    ('G.Skill', 'Ripjaws V'), ('Crucial', 'Pro'), ('TeamGroup', 'T-Force Delta RGB'), ('Patriot', 'Viper Venom'),
]
RAM_SPEEDS = {'DDR4': [(3200, 16), (3600, 18), (4000, 19)], 'DDR5': [(5200, 40), (5600, 36), (6000, 30), (6400, 32), (7200, 34)]}
RAM_LAYOUTS = [(16, 2), (16, 1), (32, 2), (32, 1), (48, 2), (64, 2), (64, 4), (96, 2), (128, 4)]

GPUS = [
    # chip, vendor, board power, base length, score, connectors, price_eur
    ('GeForce RTX 4060', 'NVIDIA', 115, 230, 64, ['8pin'], 299),
    ('GeForce RTX 4060 Ti', 'NVIDIA', 160, 245, 70, ['8pin'], 399),
    ('GeForce RTX 4070', 'NVIDIA', 200, 260, 79, ['8pin'], 569),
    ('GeForce RTX 4070 SUPER', 'NVIDIA', 220, 270, 83, ['12vhpwr'], 629),
    ('GeForce RTX 4070 Ti SUPER', 'NVIDIA', 285, 300, 88, ['12vhpwr'], 849),
    ('GeForce RTX 4080 SUPER', 'NVIDIA', 320, 320, 93, ['12vhpwr'], 1099),
    ('GeForce RTX 4090', 'NVIDIA', 450, 335, 98, ['12vhpwr'], 1899),
    ('GeForce RTX 5060', 'NVIDIA', 145, 235, 69, ['8pin'], 319),
    ('GeForce RTX 5060 Ti', 'NVIDIA', 180, 250, 75, ['8pin'], 449),
    ('GeForce RTX 5070', 'NVIDIA', 250, 280, 85, ['12vhpwr'], 649),
    ('GeForce RTX 5070 Ti', 'NVIDIA', 300, 305, 90, ['12vhpwr'], 899),
    ('GeForce RTX 5080', 'NVIDIA', 360, 325, 95, ['12vhpwr'], 1249),
    ('GeForce RTX 5090', 'NVIDIA', 575, 340, 100, ['12vhpwr'], 2399),
    ('Radeon RX 7600', 'AMD', 165, 240, 66, ['8pin'], 269),
    ('Radeon RX 7600 XT', 'AMD', 190, 255, 69, ['8pin'], 329),
    ('Radeon RX 7700 XT', 'AMD', 245, 270, 76, ['8pin', '8pin'], 439),
    ('Radeon RX 7800 XT', 'AMD', 263, 280, 80, ['8pin', '8pin'], 499),
    ('Radeon RX 7900 GRE', 'AMD', 260, 285, 82, ['8pin', '8pin'], 569),
    ('Radeon RX 7900 XT', 'AMD', 315, 300, 87, ['8pin', '8pin'], 729),
    ('Radeon RX 7900 XTX', 'AMD', 355, 320, 91, ['8pin', '8pin', '8pin'], 949),
    ('Radeon RX 9060 XT', 'AMD', 180, 250, 74, ['8pin'], 379),
    ('Radeon RX 9070', 'AMD', 220, 285, 84, ['8pin', '8pin'], 619),
    ('Radeon RX 9070 XT', 'AMD', 304, 300, 88, ['8pin', '8pin'], 699),
    ('Arc B570', 'Intel', 150, 240, 58, ['8pin'], 229),
    ('Arc B580', 'Intel', 190, 250, 63, ['8pin'], 269),
]
GPU_PARTNERS = {
    'NVIDIA': [('ASUS', 'Dual', 0, 0.0), ('ASUS', 'TUF Gaming', 25, 0.08), ('ASUS', 'ROG Strix', 40, 0.18),
               ('MSI', 'Ventus 2X', -10, -0.02), ('MSI', 'Gaming X Trio', 30, 0.1), ('MSI', 'Suprim X', 40, 0.16),
               ('Gigabyte', 'Windforce', 5, 0.0), ('Gigabyte', 'Gaming OC', 20, 0.06), ('Gigabyte', 'AORUS Master', 45, 0.2),
               ('Zotac', 'Twin Edge', -15, -0.03), ('Zotac', 'AMP', 20, 0.05), ('PNY', 'Verto', 0, -0.01)],
    'AMD': [('Sapphire', 'Pulse', 0, 0.0), ('Sapphire', 'Nitro+', 30, 0.12), ('PowerColor', 'Hellhound', 15, 0.04),
            ('PowerColor', 'Red Devil', 35, 0.12), ('XFX', 'Speedster SWFT', 5, 0.0), ('XFX', 'Speedster MERC', 30, 0.08),
            ('ASUS', 'TUF Gaming', 30, 0.08), ('Gigabyte', 'Gaming OC', 20, 0.05)],
    'Intel': [('Intel', 'Limited Edition', 0, 0.0), ('ASRock', 'Challenger', 10, -0.02), ('Sparkle', 'Titan OC', 20, 0.03)],
}

SSDS = [
    ('Samsung', '990 PRO', 'NVMe', 1.25), ('Samsung', '990 EVO Plus', 'NVMe', 1.0), ('Samsung', '870 EVO', 'SATA', 0.95),
    ('WD', 'Black SN850X', 'NVMe', 1.2), ('WD', 'Black SN770', 'NVMe', 0.95), ('WD', 'Blue SN580', 'NVMe', 0.85),
    ('Crucial', 'T500', 'NVMe', 1.1), ('Crucial', 'P3 Plus', 'NVMe', 0.8), ('Crucial', 'MX500', 'SATA', 0.85),
    ('Kingston', 'KC3000', 'NVMe', 1.05), ('Kingston', 'NV3', 'NVMe', 0.75), ('Kingston', 'A400', 'SATA', 0.65),
    ('Seagate', 'FireCuda 530R', 'NVMe', 1.15), ('Lexar', 'NM790', 'NVMe', 0.9), ('Corsair', 'MP600 PRO', 'NVMe', 1.05),
]
SSD_CAPACITIES = [(500, 45), (1000, 75), (2000, 135), (4000, 260)]

PSUS = [
    ('Corsair', 'CX', 'Bronze', 0.8), ('Corsair', 'RMe', 'Gold', 1.0), ('Corsair', 'RMx', 'Gold', 1.15), ('Corsair', 'HXi', 'Platinum', 1.6),
    ('be quiet!', 'System Power 10', 'Bronze', 0.75), ('be quiet!', 'Pure Power 12 M', 'Gold', 1.0),
    ('be quiet!', 'Straight Power 12', 'Platinum', 1.35), ('be quiet!', 'Dark Power 13', 'Titanium', 1.9),
    ('Seasonic', 'Focus GX', 'Gold', 1.1), ('Seasonic', 'Vertex PX', 'Platinum', 1.45), ('Seasonic', 'Prime TX', 'Titanium', 2.0),
    ('MSI', 'MAG A-GL', 'Gold', 0.95), ('Cooler Master', 'MWE Gold V2', 'Gold', 0.9), ('NZXT', 'C Gold', 'Gold', 1.0),
    ('Fractal', 'Ion+ 2', 'Platinum', 1.3),
]
PSU_WATTS = [550, 650, 750, 850, 1000, 1200, 1600]

CASES = [
    ('Fractal', 'North', ['ATX', 'mATX', 'ITX'], 355, 170, 139), ('Fractal', 'Pop Air', ['ATX', 'mATX', 'ITX'], 405, 170, 89),
    ('Fractal', 'Meshify 2', ['E-ATX', 'ATX', 'mATX', 'ITX'], 467, 185, 169), ('Fractal', 'Torrent Compact', ['E-ATX', 'ATX', 'mATX', 'ITX'], 330, 169, 159),
    ('Fractal', 'Terra', ['ITX'], 322, 77, 179), ('NZXT', 'H5 Flow', ['ATX', 'mATX', 'ITX'], 365, 165, 99),
    ('NZXT', 'H6 Flow', ['ATX', 'mATX', 'ITX'], 365, 163, 119), ('NZXT', 'H9 Elite', ['ATX', 'mATX', 'ITX'], 435, 165, 219),
    ('Lian Li', 'O11 Dynamic EVO', ['E-ATX', 'ATX', 'mATX', 'ITX'], 426, 167, 169), ('Lian Li', 'Lancool 216', ['E-ATX', 'ATX', 'mATX', 'ITX'], 392, 180, 109),
    ('Lian Li', 'A3-mATX', ['mATX', 'ITX'], 415, 165, 79), ('Corsair', '4000D Airflow', ['ATX', 'mATX', 'ITX'], 360, 170, 99),
    ('Corsair', '3500X', ['ATX', 'mATX', 'ITX'], 410, 170, 109), ('Corsair', '2000D Airflow', ['ITX'], 365, 70, 149),
    ('be quiet!', 'Pure Base 500DX', ['ATX', 'mATX', 'ITX'], 369, 190, 109), ('be quiet!', 'Shadow Base 800', ['E-ATX', 'ATX', 'mATX', 'ITX'], 430, 180, 189),
    ('Phanteks', 'XT Pro', ['E-ATX', 'ATX', 'mATX', 'ITX'], 415, 184, 79), ('Cooler Master', 'NR200P', ['ITX'], 336, 155, 109),
    ('Cooler Master', 'MasterBox Q300L', ['mATX', 'ITX'], 360, 159, 49), ('Montech', 'AIR 903 MAX', ['E-ATX', 'ATX', 'mATX', 'ITX'], 400, 180, 99),
]
CASE_COLOURS = [('Noir', 1.0), ('Blanc', 1.05), ('Noir RGB', 1.12), ('Blanc RGB', 1.15), ('Verre trempé', 1.08)]

COOLERS = [
    # brand, model, base_height, capacity_w, sockets, price, is_aio
    ('Noctua', 'NH-D15 G2', 168, 280, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 149, False),
    ('Noctua', 'NH-U12S redux', 158, 180, ['AM5', 'AM4', 'LGA1700'], 49, False),
    ('Noctua', 'NH-L9a', 37, 95, ['AM5', 'AM4'], 49, False),
    ('be quiet!', 'Dark Rock Pro 5', 168, 270, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 99, False),
    ('be quiet!', 'Pure Rock 2', 155, 150, ['AM5', 'AM4', 'LGA1700'], 39, False),
    ('DeepCool', 'AK400', 155, 180, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 39, False),
    ('DeepCool', 'AK620', 160, 260, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 69, False),
    ('Arctic', 'Freezer 36', 159, 200, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 35, False),
    ('Thermalright', 'Peerless Assassin 120 SE', 155, 245, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 39, False),
    ('Cooler Master', 'Hyper 212 Halo', 154, 170, ['AM5', 'AM4', 'LGA1700'], 39, False),
    ('Arctic', 'Liquid Freezer III 240', 53, 250, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 89, True),
    ('Arctic', 'Liquid Freezer III 360', 53, 320, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 109, True),
    ('NZXT', 'Kraken 240', 55, 250, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 139, True),
    ('NZXT', 'Kraken 360', 55, 320, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 179, True),
    ('Corsair', 'iCUE LINK H150i', 55, 320, ['AM5', 'AM4', 'LGA1700', 'LGA1851'], 199, True),
    ('DeepCool', 'LT720', 55, 300, ['AM5', 'AM4', 'LGA1700'], 119, True),
]
COOLER_VARIANTS = [('', 1.0), (' Black', 1.08), (' White', 1.08), (' ARGB', 1.12)]

# Relative demand of each category in single-item orders.
CATEGORY_DEMAND = {'GPU': 0.22, 'SSD': 0.18, 'RAM': 0.15, 'CPU': 0.13, 'MOTHERBOARD': 0.10,
                   'PSU': 0.08, 'COOLER': 0.08, 'CASE': 0.06}


@dataclass
class Product:
    product_id: int
    sku: str
    name: str
    brand: str
    category: str
    price_cents: int
    active: bool
    attributes: dict
    popularity: float
    origin: str = 'synthetic'

    def document(self, published_at: str) -> dict:
        return {
            'product_id': self.product_id, 'sku': self.sku, 'name': self.name, 'brand': self.brand,
            'category': self.category, 'price_cents': self.price_cents, 'active': self.active,
            'attributes': self.attributes, 'publication_version': 1, 'currency': 'EUR',
            'source_version': f'pim-{self.product_id}-v1', 'published_at': published_at,
            'validation_status': 'APPROVED', 'technical_validation_version': 'rules-v3-1',
            'source_system': 'volume-generator-v1',
        }


def _price(eur: float) -> int:
    """Round to a retail price ending in ,90 or ,99 and return integer cents."""
    whole = max(9, round(eur))
    return whole * 100 - (1 if whole % 2 else 10)


def _take(rng: random.Random, candidates: list, size: int) -> list:
    unique = list({c[0]: c for c in candidates}.values())
    rng.shuffle(unique)
    if len(unique) < size:
        raise ValueError(f'Only {len(unique)} unique names available, {size} required')
    return unique[:size]


def _cpus(rng):
    out = []
    for name, socket, memory, tdp, score, igpu, price in CPUS:
        for label, factor in CPU_PACKAGINGS:
            out.append((f'{name} {label}', 'AMD' if name.startswith('AMD') else 'Intel',
                        {'socket': socket, 'tdp_w': tdp, 'performance_score': score, 'memory_type': memory, 'integrated_gpu': igpu},
                        price * factor))
    return out


def _boards(rng):
    out = []
    for brand, lines in BOARD_LINES.items():
        for socket, chipsets in CHIPSETS.items():
            for chipset, factor in chipsets:
                for tier, line in enumerate(lines):
                    for form, suffix in BOARD_FORMS:
                        if form == 'E-ATX' and not chipset.startswith(('X', 'Z')):
                            continue
                        for wifi in ('', ' WIFI'):
                            memory = 'DDR5' if socket in ('AM5', 'LGA1851') else 'DDR4'
                            d4 = ''
                            if socket == 'LGA1700' and rng.random() < 0.5:
                                memory = 'DDR5'
                            elif socket == 'LGA1700':
                                d4 = ' D4'
                            name = f'{brand} {line} {chipset}{suffix}{d4}{wifi}'.replace('  ', ' ')
                            attrs = {'socket': socket, 'memory_type': memory, 'form_factor': form,
                                     'bios_generation': rng.randint(1, 3),
                                     'm2_slots': min(5, 1 + tier + rng.randint(0, 2) - (form == 'ITX')) or 1,
                                     'sata_ports': 2 if form == 'ITX' else rng.choice([4, 4, 6, 6, 8]),
                                     'max_memory_gb': 96 if form == 'ITX' else rng.choice([128, 192, 256] if memory == 'DDR5' else [64, 128])}
                            price = 95 * factor * (1 + 0.35 * tier) * (1.08 if wifi else 1.0) * (1.1 if form == 'E-ATX' else 1.0)
                            out.append((name, brand, attrs, price))
    return out


def _ram(rng):
    out = []
    for brand, line in RAM_KITS:
        for memory, speeds in RAM_SPEEDS.items():
            if line in ('Trident Z5 RGB', 'Ripjaws S5') and memory == 'DDR4':
                continue
            if line == 'Ripjaws V' and memory == 'DDR5':
                continue
            for speed, latency in speeds:
                for capacity, modules in RAM_LAYOUTS:
                    if memory == 'DDR4' and capacity in (48, 96):
                        continue
                    per = capacity // modules
                    name = f'{brand} {line} {capacity}GB ({modules}x{per}GB) {memory}-{speed} CL{latency}'
                    price = capacity * (2.1 if memory == 'DDR5' else 1.7) * (1 + (speed % 1000) / 4000) + 12
                    out.append((name, brand, {'memory_type': memory, 'capacity_gb': capacity, 'modules': modules}, price))
    return out


def _gpus(rng):
    out = []
    for chip, vendor, power, length, score, connectors, price in GPUS:
        for brand, line, extra_length, premium in GPU_PARTNERS[vendor]:
            for edition, factor in (('', 1.0), (' OC', 1.04)):
                name = f'{brand} {line} {chip}{edition}'
                attrs = {'board_power_w': power + (10 if edition else 0), 'length_mm': length + extra_length,
                         'performance_score': score, 'power_connectors': list(connectors)}
                out.append((name, brand, attrs, price * (1 + premium) * factor))
    return out


def _ssds(rng):
    out = []
    for brand, line, interface, factor in SSDS:
        for capacity, base in SSD_CAPACITIES:
            if interface == 'SATA' and capacity > 2000:
                continue
            for edition, extra in (('', 1.0), (' avec dissipateur', 1.1), (' (bulk)', 0.93)):
                if edition and interface == 'SATA':
                    continue
                label = f'{capacity // 1000}TB' if capacity >= 1000 else f'{capacity}GB'
                out.append((f'{brand} {line} {label}{edition}', brand, {'capacity_gb': capacity, 'interface': interface}, base * factor * extra))
    return out


def _psus(rng):
    out = []
    for brand, line, rating, factor in PSUS:
        for watts in PSU_WATTS:
            if rating == 'Bronze' and watts > 850 or rating == 'Titanium' and watts < 850:
                continue
            for atx3 in (False, True):
                eights = 2 if watts <= 650 else 3 if watts <= 850 else 4 if watts <= 1000 else 6
                connectors = {'8pin': eights, '6pin': eights, '12vhpwr': 1 if atx3 and watts >= 750 else 0}
                if atx3 and watts < 750:
                    continue
                name = f'{brand} {line} {watts}W{" ATX 3.1" if atx3 else ""}'
                out.append((name, brand, {'wattage_w': watts, 'gpu_connectors': connectors, 'efficiency': f'80PLUS {rating}'},
                            (35 + watts * 0.11) * factor * (1.06 if atx3 else 1.0)))
    return out


def _cases(rng):
    out = []
    for brand, model, forms, gpu, cooler, price in CASES:
        for colour, factor in CASE_COLOURS:
            for size, gpu_delta, cooler_delta, size_factor in (('', 0, 0, 1.0), (' XL', 30, 10, 1.25)):
                if size and 'ITX' == forms[0] and len(forms) == 1:
                    continue
                name = f'{brand} {model}{size} {colour}'
                attrs = {'motherboard_forms': list(forms), 'max_gpu_length_mm': gpu + gpu_delta, 'max_cooler_height_mm': cooler + cooler_delta}
                out.append((name, brand, attrs, price * factor * size_factor))
    return out


def _coolers(rng):
    out = []
    for brand, model, height, capacity, sockets, price, aio in COOLERS:
        for variant, factor in COOLER_VARIANTS:
            for revision, delta in (('', 0), (' V2', 10)):
                name = f'{brand} {model}{variant}{revision}'
                attrs = {'sockets': list(sockets), 'height_mm': height if aio else height + (2 if revision else 0),
                         'cooling_capacity_w': capacity + delta}
                out.append((name, brand, attrs, price * factor * (1.05 if revision else 1.0)))
    return out


BUILDERS = {'CPU': _cpus, 'MOTHERBOARD': _boards, 'RAM': _ram, 'GPU': _gpus,
            'SSD': _ssds, 'PSU': _psus, 'CASE': _cases, 'COOLER': _coolers}
SKU_CODES = {'CPU': 'CPU', 'MOTHERBOARD': 'MB', 'RAM': 'RAM', 'GPU': 'GPU', 'SSD': 'SSD', 'PSU': 'PSU', 'CASE': 'CASE', 'COOLER': 'COOL'}


def build_catalog(rng: random.Random, scale: float = 1.0) -> list[Product]:
    products: list[Product] = []
    next_id = PRODUCT_ID_START
    for category, size in CATEGORY_SIZES.items():
        wanted = max(4, round(size * scale))
        chosen = _take(rng, BUILDERS[category](rng), wanted)
        chosen.sort(key=lambda c: c[0])
        for rank, (name, brand, attrs, price) in enumerate(chosen):
            # Zipf-like popularity inside a category: a few best sellers, a long tail.
            popularity = 1.0 / (1 + rng.random() * len(chosen)) ** 0.9
            products.append(Product(
                product_id=next_id, sku=f'MHV-{SKU_CODES[category]}-{next_id}', name=name, brand=brand,
                category=category, price_cents=_price(price * rng.uniform(0.97, 1.03)),
                active=rng.random() > 0.03, attributes=attrs, popularity=popularity))
            next_id += 1
    return products


# --------------------------------------------------------------------------- real catalogue

REAL_CATALOG = Path(__file__).with_name('catalog_real.csv')
# Current-generation products missing from the 2022-2023 source, completed from the synthetic model.
RECENT_ADDITIONS = {
    'CPU': (r'Ryzen \d 9\d{3}|Core Ultra', 14),
    'MOTHERBOARD': (r'B850|X870|B860|Z890', 30),
    'RAM': (r'DDR5-(?:6000|6400|7200)', 16),
    'GPU': (r'RTX 50\d0|RX 90\d0', 30),
    'SSD': (r'990 EVO Plus|T500|NV3|SN850X', 8),
    'PSU': (r'ATX 3\.1', 14),
    'COOLER': (r'NH-D15 G2|Peerless Assassin|Liquid Freezer III|Kraken|AK620|Freezer 36', 10),
    'CASE': (r'North|3500X|Lancool 216|Pop Air|XT Pro', 6),
}


def build_real_catalog(rng: random.Random, scale: float = 1.0) -> list[Product]:
    """Curated real products (prepare_real_catalog.py) plus a small set of current-generation products."""
    with REAL_CATALOG.open(encoding='utf-8', newline='') as stream:
        real = list(csv.DictReader(stream))
    products: list[Product] = []
    names: set[str] = set()
    next_id = PRODUCT_ID_START
    for category in CATEGORY_SIZES:
        rows = [r for r in real if r['category'] == category]
        if scale < 1:
            rows = sorted(rng.sample(rows, max(4, round(len(rows) * scale))), key=lambda r: (r['brand'].lower(), r['name'].lower()))
        chosen = [(r['name'], r['brand'], json.loads(r['attributes_json']), float(r['price_eur']), 'real', 1.0) for r in rows]
        pattern, count = RECENT_ADDITIONS[category]
        recent = [c for c in BUILDERS[category](rng) if re.search(pattern, c[0])]
        recent = sorted({c[0]: c for c in recent}.values(), key=lambda c: c[0])
        rng.shuffle(recent)
        chosen += [(n, b, a, p, 'synthetic', 2.0) for n, b, a, p in recent[:max(1, round(count * scale))]]
        for name, brand, attrs, price, origin, boost in chosen:
            if name.lower() in names:
                continue
            names.add(name.lower())
            popularity = boost / (1 + rng.random() * len(chosen)) ** 0.9
            products.append(Product(
                product_id=next_id, sku=f'MHV-{SKU_CODES[category]}-{next_id}', name=name, brand=brand,
                category=category, price_cents=_price(price), active=rng.random() > 0.03,
                attributes=attrs, popularity=popularity, origin=origin))
            next_id += 1
    return products
