"""Before/after report for the jury (step 10), rebuilt from the measurements already committed in docs/evidence/.

Reads only the JSON files of steps 2 to 18 (nothing is measured again, so the report is reproducible) and writes:
  docs/evidence/rapport/*.svg   one before/after bar chart per measured optimisation (light and dark themes)
  docs/evidence/RAPPORT.md      problem, before, after, key execution plan and decision record for each step

Usage (repository root):
    python scripts/build-evidence-report.py
"""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'docs/evidence'
CHARTS = EVIDENCE / 'rapport'
# Validated categorical slots 1 and 2 (light / dark), see the data visualisation palette.
BEFORE = ('#eb6834', '#d95926')
AFTER = ('#2a78d6', '#3987e5')


def load(path):
    return json.loads((EVIDENCE / path).read_text(encoding='utf-8'))


def fr(value, digits=1):
    text = f'{value:,.{digits}f}'.replace(',', ' ').replace('.', ',')
    return text[:-2] if digits and text.endswith(',0') else text


def bar_chart(name, title, unit, rows, digits=1, better='higher', legend=('Avant', 'Après')):
    """Grouped horizontal bars, one row per case, before above after, value labelled at the end of each bar."""
    width, left, right, top, row_h, bar_h = 720, 230, 110, 78, 58, 18
    height = top + row_h * len(rows) + 30
    peak = max(max(b, a) for _, b, a in rows) or 1
    scale = (width - left - right) / peak
    out = [(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-labelledby="t">'),
           f'<title id="t">{escape(title)} ({escape(unit)})  : {escape(legend[0])} / {escape(legend[1])}</title>',
           ('<style>.s{fill:#fcfcfb}.p{fill:#0b0b0b}.m{fill:#52514e}.g{stroke:#d9d8d3}'
           f'.b{{fill:{BEFORE[0]}}}.a{{fill:{AFTER[0]}}}text{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif}}'
           '@media (prefers-color-scheme:dark){.s{fill:#1a1a19}.p{fill:#f0efec}.m{fill:#c3c2b7}.g{stroke:#383835}'
           f'.b{{fill:{BEFORE[1]}}}.a{{fill:{AFTER[1]}}}}}</style>'),
           f'<rect class="s" width="{width}" height="{height}" rx="8"/>',
           f'<text class="p" x="20" y="30" font-size="16" font-weight="600">{escape(title)}</text>',
           (f'<text class="m" x="20" y="50" font-size="12">{escape(unit)} · '
            f'{"plus haut" if better == "higher" else "plus bas"} = mieux</text>'),
           (f'<rect class="b" x="{width - 330}" y="40" width="12" height="12" rx="2"/>'
            f'<text class="m" x="{width - 312}" y="50" font-size="12">{escape(legend[0])}</text>'),
           (f'<rect class="a" x="{width - 170}" y="40" width="12" height="12" rx="2"/>'
            f'<text class="m" x="{width - 152}" y="50" font-size="12">{escape(legend[1])}</text>'),
           f'<line class="g" x1="{left}" x2="{left}" y1="{top - 8}" y2="{height - 22}" stroke-width="1"/>']
    for i, (label, before, after) in enumerate(rows):
        y = top + i * row_h
        out.append(f'<text class="p" x="{left - 12}" y="{y + bar_h + 3}" font-size="13" text-anchor="end">'
                   f'{escape(label)}</text>')
        for j, (value, cls, who) in enumerate(((before, 'b', legend[0]), (after, 'a', legend[1]))):
            by = y + j * (bar_h + 2)
            w = max(2.0, value * scale)
            out.append(f'<path class="{cls}" d="M{left},{by} h{w - 4:.1f} a4,4 0 0 1 4,4 v{bar_h - 8} '
                       f'a4,4 0 0 1 -4,4 h-{w - 4:.1f} z"><title>{escape(label)}, {who} : '
                       f'{fr(value, digits)} {escape(unit)}</title></path>')
            out.append(f'<text class="m" x="{left + w + 6:.1f}" y="{by + 13}" font-size="12">{fr(value, digits)}</text>')
    out.append('</svg>')
    CHARTS.mkdir(exist_ok=True)
    (CHARTS / f'{name}.svg').write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
    return f'![{title}](rapport/{name}.svg)'


def plan(lines, keep=4):
    picked = [line.strip() for line in lines if any(k in line for k in ('Scan', 'Result', 'Append', 'Aggregate'))]
    return '```text\n' + '\n'.join(line[:150] for line in picked[:keep]) + '\n```'


def n(value):
    return f'{value:,}'.replace(',', ' ')


def gain(before, after, higher=True):
    ratio = after / before if higher else before / after
    return f'× {fr(ratio)}'


def step2():
    b, a = load('etape2-triggers/before.json'), load('etape2-triggers/after.json')
    conc = [(f"{x['clients']} client{'s' if x['clients'] > 1 else ''}", x['cycles_per_second'], y['cycles_per_second'])
            for x, y in zip(b['concurrency'], a['concurrency'], strict=True)]
    chart = bar_chart('etape2-reservations', 'Réservations de stock concurrentes', 'cycles par seconde', conc)
    bi, ai = b['load']['invoices'], a['load']['invoices']
    rate_b, rate_a = bi['loaded'] / bi['seconds'], ai['loaded'] / ai['seconds']
    return f"""## Étape 2 : coût des triggers ([ADR 0011](../ADR/0011-optimisation-des-triggers.md), [détail](etape2-triggers/report.md))

**Problème.** Le contrôle des factures relisait toute la table à chaque insertion, et la réservation de stock verrouillait l'entrepôt entier.

| Mesure | Avant | Après | Gain |
|---|---|---|---|
| Factures chargées | {n(bi['loaded'])} / {n(bi['expected'])} en {fr(bi['seconds'])} s (abandon) | {n(ai['loaded'])} / {n(ai['expected'])} en {fr(ai['seconds'])} s | {gain(rate_b, rate_a)} en débit |
| Réservations, 50 clients | {fr(conc[2][1])} cycles/s | {fr(conc[2][2])} cycles/s | {gain(conc[2][1], conc[2][2])} |

{chart}

Plan clé : le contrôle d'une facture, global avant, ciblé après.

{plan(b['plans']['invoice_check_global'], 3)}
{plan(a['plans']['invoice_check_targeted'], 3)}
"""


def step4():
    b, a = load('etape4-stock/before.json'), load('etape4-stock/after.json')
    rows = [(f"{x['clients']} client{'s' if x['clients'] > 1 else ''}", x['checkouts_per_second'], y['checkouts_per_second'])
            for x, y in zip(b['throughput'], a['throughput'], strict=True)]
    chart = bar_chart('etape4-checkout', 'Commandes réservées en parallèle', 'commandes par seconde', rows)
    p95 = [(x['latency_ms_p95'], y['latency_ms_p95']) for x, y in zip(b['throughput'], a['throughput'], strict=True)]
    last_b, last_a = b['last_units'], a['last_units']
    return f"""## Étape 4 : stock sous forte affluence ([ADR 0013](../ADR/0013-stock-forte-affluence.md), [détail](etape4-stock/README.md))

**Problème.** Un verrou par entrepôt sérialisait toutes les commandes, même sur des produits différents.

| Mesure | Avant | Après |
|---|---|---|
| 50 clients : commandes/s | {fr(rows[2][1])} | **{fr(rows[2][2])}** ({gain(rows[2][1], rows[2][2])}) |
| 50 clients : p95 | {fr(p95[2][0], 0)} ms | **{fr(p95[2][1], 0)} ms** |
| {last_b['buyers']} acheteurs pour {last_b['units']} unités | {last_b['reserved']} réservées, stock final {last_b['final_quantity']} | **{last_a['reserved']} réservées, stock final {last_a['final_quantity']}** |

{chart}
"""


def step5b():
    b, a = load('etape5b-frais-de-port/before.json'), load('etape5b-frais-de-port/after.json')
    chart = bar_chart('etape5b-commande', "Insertion d'une commande avec ses contrôles", 'millisecondes par commande',
                      [('Médiane', b['order_ms_p50'], a['order_ms_p50']), ('95e centile', b['order_ms_p95'], a['order_ms_p95'])],
                      better='lower')
    check = a['functions']['check_order_shipping']
    return f"""## Étape 5b : frais de port ([ADR 0019](../ADR/0019-frais-de-port.md), [détail](etape5b-frais-de-port/README.md))

**Problème.** Ajouter des frais de port (5,90 €, offerts dès 100 €), contrôlés en base, sans ralentir la commande.
Le total d'une commande devient lignes − remise + frais de port, et les frais de port suivent un tarif daté.

{chart}

Le nouveau contrôle coûte {fr(check['total_ms'] / check['calls'], 2)} ms par commande ; l'écart global est dans le bruit de la machine.
"""


def step6():
    pairs = [('Nominal (27 req/s)', 'load-6a-A1-nominal.json', 'load-6b-final-nominal.json'),
             ('Rafale (49 req/s)', 'load-cat-A1-burst.json', 'load-cat-B1-burst.json')]
    rows, table = [], []
    for label, before, after in pairs:
        b, a = load('etape6-charge/' + before)['overall'], load('etape6-charge/' + after)['overall']
        rows.append((label, b['completed_rps'], a['completed_rps']))
        table.append(f"| {label} | {fr(b['completed_rps'])} req/s, {fr(b['success_rate'] * 100)} %, p50 {fr(b['latency_ms_p50'], 0)} ms "
                     f"| **{fr(a['completed_rps'])} req/s, {fr(a['success_rate'] * 100)} %, p50 {fr(a['latency_ms_p50'], 0)} ms** |")
    chart = bar_chart('etape6-charge', 'Black Friday : requêtes réussies', 'requêtes réussies par seconde', rows)
    return f"""## Étape 6 : tenue de charge Black Friday ([ADR 0015](../ADR/0015-tenue-de-charge-black-friday.md), [détail](etape6-charge/README.md))

**Problème.** Au niveau nominal du scénario, le catalogue saturait (`503 CATALOGUE_UNAVAILABLE`) et la médiane dépassait 5 s.
Avant : sans les correctifs (nominal : avant 6a ; rafale : avant 6b, avec 6a). Solutions : pool de connexions et cache des jetons (6a), cache Redis et workers multiples du catalogue, file d'attente du checkout (6b).

| Niveau | Avant | Après |
|---|---|---|
{chr(10).join(table)}

{chart}

Le niveau stress (245 req/s) dépasse la machine de test : le générateur lui-même plafonne (voir le détail).
"""


def step7():
    d = load('etape7-logistique/indicator-queries.json')
    cases = [('Indicateurs, une journée', 'indicators_one_day'), ('Indicateurs, mois du Black Friday', 'indicators_black_friday_month'),
             ('Alertes', 'alerts')]
    rows = [(label, d['without_020'][k]['execution_ms'], d['with_020'][k]['execution_ms']) for label, k in cases]
    chart = bar_chart('etape7-indicateurs', 'Tableau de bord logistique', 'millisecondes', rows, better='lower')
    return f"""## Étape 7 : tableaux de bord logistiques ([ADR 0016](../ADR/0016-tableaux-de-bord-logistiques.md), [détail](etape7-logistique/README.md))

**Problème.** Les indicateurs parcouraient les {n(d['parcels'])} colis à chaque affichage.
Migration 020 : index couvrants par date d'expédition, de livraison et de retour.

{chart}

Plan clé, indicateurs d'une journée : parcours séquentiel avant, index seul après.

{plan(d['without_020']['indicators_one_day']['scans'], 1)}
{plan(d['with_020']['indicators_one_day']['scans'], 1)}
"""


def step9():
    d = load('etape9-partitionnement-retours/partitioning.json')
    logs = d['application_logs']
    rows = [('Recherche d\'une commande', d['orders']['plain']['lookup_by_order_id']['execution_ms'],
             d['orders']['part']['lookup_by_order_id']['execution_ms'])]
    lookup = bar_chart('etape9-recherche', 'Partitionner orders ? Recherche par numéro', 'millisecondes', rows, digits=2,
                       better='lower', legend=('Table normale (gardée)', 'Partitionnée'))
    purge = bar_chart('etape9-purge', 'Purge des journaux techniques (7 jours gardés)', 'secondes',
                      [('Purge', logs['plain_delete']['seconds'], logs['partitioned_drop']['seconds'])], digits=2,
                      better='lower', legend=('Table normale', 'Partitionnée (adoptée)'))
    wal = bar_chart('etape9-wal', 'Journal écrit par la purge (WAL)', 'mégaoctets',
                    [('Purge', logs['plain_delete']['wal_mb'], logs['partitioned_drop']['wal_mb'])], better='lower',
                    legend=('Table normale', 'Partitionnée (adoptée)'))
    return f"""## Étape 9 : partitionnement mesuré ([ADR 0018](../ADR/0018-partitionnement-et-retours.md), [détail](etape9-partitionnement-retours/README.md))

**Problème.** Le plan prévoyait de partitionner `orders`, `payments` et `shipment_events`. Chaque candidat a été mesuré d'abord, en copie normale contre copie partitionnée.
Décision : seuls les journaux techniques sont partitionnés ; partitionner `orders` aurait ralenti la requête la plus fréquente.

{lookup}

{plan(d['orders']['plain']['lookup_by_order_id']['plan_head'], 1)}
{plan(d['orders']['part']['lookup_by_order_id']['plan_head'], 3)}

{purge}

{wal}
"""


def correctness():
    promo, stock = load('etape3-promo/promo-race.json'), load('etape4-stock/after.json')['last_units']
    clicks = load('etape8-clics/ingestion.json')['runs'][0]
    race = promo['race_with_code']
    return f"""## Règles métier sous concurrence (preuves sans « avant »)

Ces étapes ajoutent des règles ; la preuve est qu'elles tiennent sous charge, et qu'un test négatif couvre chacune.

| Étape | Preuve | Résultat |
|---|---|---|
| 3, codes promo ([ADR 0012](../ADR/0012-codes-promo.md), [détail](etape3-promo/README.md)) | {n(race['attempts'])} commandes, {race['workers']} en parallèle, sur un code limité à {n(promo['parameters']['limit'])} | **{n(race['accepted'])} acceptées**, {n(race['exhausted'])} refusées, {race['other']} autre erreur ; compteur final {n(promo['final_state']['used_count'])} |
| 4, dernières unités ([détail](etape4-stock/README.md)) | {stock['buyers']} acheteurs pour {stock['units']} unités | **{stock['reserved']} réservées**, {stock['refused_insufficient_stock']} refusées, stock final {stock['final_quantity']} |
| 5, logistique ([ADR 0014](../ADR/0014-logistique-jusqu-a-la-livraison.md), [détail](etape5-logistique/README.md)) | machine à états du colis en base | une transition illégale par test, refusée ; 2 950 646 lignes d'historique importées |
| 8, clics ([ADR 0017](../ADR/0017-clics-et-paniers-abandonnes.md), [détail](etape8-clics/README.md)) | réception des événements de navigation | {fr(clicks['events_per_second'], 0)} événements/s, {clicks['events_dropped']} perdu ; paniers abandonnés détectés par Spark |
| 9, retours ([ADR 0018](../ADR/0018-partitionnement-et-retours.md)) | 15 tests négatifs, parcours réel | jamais plus que livré, jamais remboursé deux fois |
"""


def median(values):
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def guarantee(report, product, name):
    return next(g for g in report['products'][product]['guarantees'] if g['guarantee'] == name)


def data_platform():
    """Steps 12 to 18: the data platform (course notions), from their committed measurements."""
    first, sql = load('etape12-stockage-calcul/decoupling-first-run.json'), load('etape12-stockage-calcul/sql-benchmark.json')
    overview = sql['queries']['overview (gold, 1 row)']
    before13, after13 = load('etape13-contrats/live-before.json'), load('etape13-contrats/live-after.json')
    classified = bar_chart('etape13-classement', 'Chiffre d\'affaires classé par catégorie (contrat de données)', 'pour cent',
                           [('Publication servie', guarantee(before13, 'analytics.release', 'completeness.classified_revenue')['measured'],
                             guarantee(after13, 'analytics.release', 'completeness.classified_revenue')['measured'])])
    inc, opt = load('etape14-streaming/stream-ingest-incremental.json'), load('etape14-streaming/stream-ingest-compaction.json')
    platform = load('etape14-streaming/compaction-platform.json')
    stream = bar_chart('etape14-streaming', 'Streaming : 30 micro-lots de 1 000 événements', 'secondes au total',
                       [('Règles par lot', inc['before']['total'], inc['after']['total']),
                        ('Compactage (lots 2 à 30)', sum(opt['after']['seconds_per_batch'][1:]),
                         sum(opt['after_optimize']['seconds_per_batch'][1:]) + sum(opt['after_optimize']['compaction_seconds']))],
                       better='lower')
    clicks = bar_chart('etape14-clics', 'Question DuckDB sur les clics après compactage', 'secondes (médiane de 3)',
                       [(f"{n(platform['duckdb_after']['rows'])} clics", median(platform['duckdb_before']['query_s']),
                         median(platform['duckdb_after']['query_s']))], digits=2, better='lower')
    mem_b, mem_a = load('etape15-batch-memoire/before-run1.json'), load('etape15-batch-memoire/after-run1.json')
    memory = bar_chart('etape15-memoire', 'Recalcul analytique complet : mémoire au pic', 'Mio (limite : 4 096)',
                       [('Non récupérable (anon)', mem_b['peak_anon_mib'], mem_a['peak_anon_mib']),
                        ('Cgroup, cache compris', mem_b['cgroup_peak_mib'], mem_a['cgroup_peak_mib'])], digits=0, better='lower')
    replays = [load('etape16-rejeu/replay-chunk-5000.json'), load('etape16-rejeu/replay-chunk-20000.json')]
    api_b, api_a = load('etape17-spof/analytics-api-before.json'), load('etape17-spof/analytics-api-after-warm.json')
    api = bar_chart('etape17-api', 'API analytique, 20 clients pendant 60 s', 'requêtes réussies',
                    [('Réussies', api_b['statuses'].get('200', 0), api_a['statuses'].get('200', 0))], digits=0)
    drills = {c['component']: c for c in load('etape17-spof/drill-run1.json')['components'][:6]}
    drills.update({c['component']: c for c in load('etape17-spof/drill-run2.json')['components']})
    drill_rows = '\n'.join(
        f"| `{name}` | {fr(c['success_percent']['outage'].get('catalogue_list', 0), 0)} % | "
        f"{fr(c['success_percent']['outage'].get('compatible_parts', 0), 0)} % | "
        f"{fr(c['success_percent']['outage'].get('checkout', 0), 0)} % | {fr(c['seconds_to_steady_after_start'])} s |"
        for name, c in drills.items())
    etl = [load(f'etape18-reverse-etl/run-{x}.json') for x in ('a-idempotence', 'b-top9', 'c-top10', 'd-idempotence')]
    etl_rows = '\n'.join(f"| top {r['top']} | {r['changes']} | {fr(r['seconds'])} s | "
                         f"{fr(r['published_in_shop_s']) + ' s' if r.get('published_in_shop_s') else '—'} |" for r in etl)
    return f"""## Plateforme de données (étapes 12 à 18, notions du cours)

### Étape 12 : stockage et calcul séparés ([ADR 0021](../ADR/0021-decouplage-stockage-calcul.md), [détail](etape12-stockage-calcul/README.md))

Le recalcul analytique tourne dans un conteneur à la demande, qui démarre, publie et disparaît : **{fr(first['batch_run']['wall_seconds'])} s** au volume complet, 0 Mo hors exécution, au lieu de 2,5 Go réservés en permanence. Un second moteur (DuckDB) lit les mêmes tables Delta sans copie, avec un compte en lecture seule : **{fr(overview['wall_s']['median'])} s** par question, dont {fr(overview['query_s']['median'], 2)} s de requête et {fr(overview['peak_rss_mb']['median'], 0)} Mo de mémoire.

### Étape 13 : contrats de données ([ADR 0022](../ADR/0022-contrats-de-donnees.md), [détail](etape13-contrats/README.md))

Quatre produits de données ont un propriétaire, des garanties mesurées en direct et une politique de version vérifiée par la CI. La première mesure a révélé que le pipeline ne classait que 100 produits sur 1 916.

{classified}

### Étape 14 : goulot du streaming ([détail](etape14-streaming/README.md))

Les règles s'appliquent aux seules identités du lot, et chaque worker compacte ses propres tables. Les tables produites sont identiques, ligne à ligne.

{stream}

{clicks}

### Étape 15 : marge mémoire du batch ([détail](etape15-batch-memoire/README.md))

Instantané source libéré au fur et à mesure, tas Spark ajusté à la mesure, budget vérifié au démarrage. La publication est identique.

{memory}

### Étape 16 : rejeu Kafka, architecture Kappa ([ADR 0023](../ADR/0023-rejeu-kafka-kappa.md), [détail](etape16-rejeu/README.md))

| Lots | Événements relus depuis l'offset 0 | Durée | Débit | Tables identiques au lake |
|---|---|---|---|---|
""" + '\n'.join(f"| {n(r['chunk_size'])} offsets | {n(r['records'])} | {fr(r['replay_seconds'])} s | {fr(r['records_per_second'], 0)} /s | "
                f"{'oui' if r['identical'] else 'non'} |" for r in replays) + f"""

Le journal Kafka n'était pas sur le volume persistant, et il était gardé 7 jours. Il a été migré sans perte (389 fichiers vérifiés par MD5), avec une conservation illimitée des événements métier.

### Étape 17 : points uniques de défaillance ([ADR 0024](../ADR/0024-points-uniques-de-defaillance.md), [détail](etape17-spof/README.md))

Chaque composant a été arrêté 60 s, avec la sonde des parcours réels. Aucune commande n'a été perdue sur 226.

| Composant arrêté | Catalogue pendant la panne | Compatibilités | Commande | Reprise |
|---|---|---|---|---|
{drill_rows}

La mesure de référence a révélé l'API analytique tuée en boucle par manque de mémoire. Le document est maintenant chargé une fois par publication :

{api}

### Étape 18 : reverse ETL des meilleures ventes ([ADR 0025](../ADR/0025-reverse-etl-meilleures-ventes.md), [détail](etape18-reverse-etl/README.md))

Les 10 meilleures ventes de chaque catégorie sont calculées dans le lake, écrites dans le PIM comme révisions approuvées, puis publiées par product-sync jusqu'à la boutique (badge, tri, accueil).

| Passage | Écritures | Durée du job | Délai du lake à la boutique |
|---|---|---|---|
{etl_rows}
"""


def main():
    sections = [step2(), step4(), step5b(), step6(), step7(), step9(), correctness(), data_platform()]
    head = """# Rapport avant/après : Black Friday et logistique

Généré par `python scripts/build-evidence-report.py` à partir des mesures enregistrées dans `docs/evidence/` ; ne pas modifier à la main.
Toutes les mesures ont été prises sur la base de mesure `market_volume` (200 000 commandes, 279 378 colis) ou à travers la passerelle réelle.
Matrice de conformité : [matrice-conformite.md](matrice-conformite.md). Démonstration : [GUIDE-SOUTENANCE.md](GUIDE-SOUTENANCE.md).
Dans les graphiques, la barre orange est la mesure avant, la barre bleue la mesure après ; le chiffre est écrit au bout de chaque barre.
"""
    (EVIDENCE / 'RAPPORT.md').write_text(head + '\n' + '\n'.join(sections), encoding='utf-8', newline='\n')
    print(f'RAPPORT.md and {len(list(CHARTS.glob("*.svg")))} charts written')


if __name__ == '__main__':
    main()
