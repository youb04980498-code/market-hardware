"""Builds the platform report for the defence: docs/rapport/Market-Hardware-Rapport.docx (+ figures).

Figures are drawn from the measurements committed in docs/evidence/. Needs python-docx and matplotlib, which are not
project dependencies (use a separate virtual environment). The PDF is exported from the .docx by Microsoft Word:
    python scripts/build-platform-report.py
    powershell -File scripts/export-report-pdf.ps1
"""
import json
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'docs/evidence'
OUT = ROOT / 'docs/rapport'
FIG = OUT / 'figures'
INK, MUTED, BEFORE, AFTER, ACCENT = '#1f2a33', '#5b6770', '#d9822b', '#2563a8', '#20583f'


def load(path):
    return json.loads((EVIDENCE / path).read_text(encoding='utf-8'))


def fr(value, digits=1):
    text = f'{value:,.{digits}f}'.replace(',', ' ').replace('.', ',')
    return text[:-2] if digits and text.endswith(',0') else text


# ---------------------------------------------------------------------------------------------------------- figures
def style(ax, title, xlabel=''):
    ax.set_title(title, loc='left', fontsize=12, color=INK, fontweight='bold', pad=12)
    ax.set_xlabel(xlabel, color=MUTED, fontsize=9)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    ax.spines['left'].set_color('#c9cfd4')
    ax.spines['bottom'].set_color('#c9cfd4')
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.grid(axis='x', color='#e6e9ec', linewidth=0.8)
    ax.set_axisbelow(True)


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    path = FIG / f'{name}.png'
    fig.savefig(path, dpi=200, bbox_inches='tight', facecolor='white')
    plt.close(fig)
    return path


def figure_architecture():
    fig, ax = plt.subplots(figsize=(10, 5.6))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 60)
    ax.axis('off')
    layers = [
        (52, 'Entrée', ['Navigateur\n(boutique, admin)', 'Traefik\nroutes, jetons, limites']),
        (41, 'Services', ['Auth', 'Orders\n+ Saga', 'Inventory', 'Payments', 'Catalogue\nGraphQL', 'Assistant\nPC', 'API\nanalytique']),
        (30, 'Stockage', ['PostgreSQL\n4 schémas', 'MongoDB\ncatalogue', 'Neo4j\ncompatibilités', 'Redis', 'UnoPim\n(PIM)']),
        (19, 'Événements', ['Outbox → Kafka', 'Factures PDF', 'E-mails\n(Mailpit)', 'Spark\nstreaming']),
        (8, 'Analytique', ['MinIO + Delta\n4 zones', 'Batch\nà la demande', 'DuckDB', 'Reverse ETL']),
    ]
    for y, label, boxes in layers:
        ax.text(1, y + 3.2, label, fontsize=10, fontweight='bold', color=ACCENT, va='center')
        width = 80 / len(boxes)
        for i, text in enumerate(boxes):
            x = 19 + i * width
            ax.add_patch(plt.Rectangle((x, y), width - 1.2, 6.5, facecolor='#eef3f8', edgecolor='#9fb3c8',
                                       linewidth=0.9))
            ax.text(x + (width - 1.2) / 2, y + 3.25, text, ha='center', va='center', fontsize=7.2, color=INK,
                    linespacing=1.15)
    for y in (49.5, 38.5, 27.5, 16.5):
        ax.annotate('', xy=(59, y - 1.2), xytext=(59, y + 1.2), arrowprops={'arrowstyle': '->', 'color': MUTED})
    ax.text(1, 1.5, 'Surveillance transversale : Prometheus, Grafana, Alertmanager, OpenTelemetry et Jaeger.',
            fontsize=8.5, color=MUTED)
    return save(fig, 'architecture')


def figure_gains():
    rows = [('Chargement des factures (étape 2)', 266.9), ('Requête sur les clics (étape 14)', 34 / 0.25),
            ('Commandes par seconde à 50 clients (étape 4)', 8.9), ('Réservations de stock à 50 clients (étape 2)', 4.8),
            ('Médiane en rafale Black Friday (étape 6)', 15020 / 79)]
    rows.sort(key=lambda r: r[1])
    fig, ax = plt.subplots(figsize=(9, 3.6))
    bars = ax.barh([r[0] for r in rows], [r[1] for r in rows], color=AFTER, height=0.55)
    ax.set_xscale('log')
    for bar, (_, value) in zip(bars, rows):
        ax.text(bar.get_width() * 1.08, bar.get_y() + bar.get_height() / 2, f'× {fr(value, 1)}', va='center',
                fontsize=9, color=INK)
    style(ax, 'Gains mesurés avant / après (échelle logarithmique)', 'facteur d\'amélioration')
    ax.set_xlim(1, 1500)
    ax.set_xticks([1, 10, 100, 1000], ['× 1', '× 10', '× 100', '× 1 000'])
    return save(fig, 'gains')


def figure_black_friday():
    load_test = [('Nominal (27 req/s)', 85.9, 99.9), ('Rafale (49 req/s)', 24.0, 98.1)]
    fig, ax = plt.subplots(figsize=(9, 2.8))
    y = range(len(load_test))
    ax.barh([i + 0.2 for i in y], [r[1] for r in load_test], height=0.38, color=BEFORE, label='Avant')
    ax.barh([i - 0.2 for i in y], [r[2] for r in load_test], height=0.38, color=AFTER, label='Après')
    for i, (_, before, after) in enumerate(load_test):
        ax.text(before + 1, i + 0.2, f'{fr(before)} %', va='center', fontsize=9, color=INK)
        ax.text(after + 1, i - 0.2, f'{fr(after)} %', va='center', fontsize=9, color=INK)
    ax.set_yticks(list(y), [r[0] for r in load_test])
    ax.set_xlim(0, 112)
    ax.legend(frameon=False, fontsize=9, loc='lower right')
    style(ax, 'Black Friday : requêtes réussies (étape 6)', 'pour cent des requêtes')
    return save(fig, 'black-friday')


def figure_inventions():
    bench = load('etape23-banc-assistant/results-before.json')
    models = list(bench['models'].items())
    fig, ax = plt.subplots(figsize=(9, 2.9))
    y = range(len(models))
    raw = [m['llm_raw']['inventions'] for _, m in models]
    grounded = [m['llm_grounded']['inventions'] for _, m in models]
    ax.barh([i + 0.2 for i in y], raw, height=0.38, color=BEFORE, label='Réponse brute du modèle')
    ax.barh([i - 0.2 for i in y], grounded, height=0.38, color=AFTER, label='Après le garde-fou')
    for i in y:
        ax.text(raw[i] + 2, i + 0.2, str(raw[i]), va='center', fontsize=9, color=INK)
        ax.text(grounded[i] + 2, i - 0.2, str(grounded[i]), va='center', fontsize=9, color=INK)
    ax.set_yticks(list(y), [name for name, _ in models])
    ax.legend(frameon=False, fontsize=9, loc='lower right')
    style(ax, 'Valeurs inventées par l\'IA sur 60 phrases (300 valeurs) — étape 23', 'valeurs inventées')
    return save(fig, 'inventions-ia')


# ---------------------------------------------------------------------------------------------------------- document
def shade(cell, color):
    properties = cell._tc.get_or_add_tcPr()
    fill = OxmlElement('w:shd')
    fill.set(qn('w:val'), 'clear')
    fill.set(qn('w:color'), 'auto')
    fill.set(qn('w:fill'), color)
    properties.append(fill)


def table(doc, header, rows, widths=None):
    grid = doc.add_table(rows=1, cols=len(header))
    grid.style = 'Table Grid'
    grid.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, text in enumerate(header):
        cell = grid.rows[0].cells[i]
        cell.text = ''
        run = cell.paragraphs[0].add_run(text)
        run.bold = True
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        shade(cell, '20583F')
    for values in rows:
        cells = grid.add_row().cells
        for i, text in enumerate(values):
            cells[i].text = ''
            run = cells[i].paragraphs[0].add_run(str(text))
            run.font.size = Pt(9)
    if widths:
        for row in grid.rows:
            for i, width in enumerate(widths):
                row.cells[i].width = Cm(width)
    doc.add_paragraph()
    return grid


def bullets(doc, items):
    for item in items:
        paragraph = doc.add_paragraph(style='List Bullet')
        if isinstance(item, tuple):
            paragraph.add_run(item[0]).bold = True
            paragraph.add_run(item[1])
        else:
            paragraph.add_run(item)


def picture(doc, path, caption, width=16):
    doc.add_picture(str(path), width=Cm(width))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    note = doc.add_paragraph(caption)
    note.alignment = WD_ALIGN_PARAGRAPH.CENTER
    note.runs[0].italic = True
    note.runs[0].font.size = Pt(9)
    note.runs[0].font.color.rgb = RGBColor(0x5B, 0x67, 0x70)


def build():
    figures = {'architecture': figure_architecture(), 'gains': figure_gains(), 'bf': figure_black_friday(),
               'ia': figure_inventions()}
    proof = load('etape25-preuve-neo4j/run.json')
    invoices, mails = load('etape20-factures/run.json'), load('etape21-e-mails/run.json')
    builder = load('etape22-pc-builder/run.json')
    holdout = load('etape23-banc-assistant/rules-holdout.json')

    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.PORTRAIT
    for side in ('left_margin', 'right_margin'):
        setattr(section, side, Cm(2.2))
    base = doc.styles['Normal']
    base.font.name = 'Calibri'
    base.font.size = Pt(10.5)
    for level, size in ((1, 16), (2, 13)):
        heading = doc.styles[f'Heading {level}']
        heading.font.name = 'Calibri'
        heading.font.size = Pt(size)
        heading.font.color.rgb = RGBColor(0x20, 0x58, 0x3F)

    # Title page
    for _ in range(6):
        doc.add_paragraph()
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run('Market Hardware')
    run.bold, run.font.size = True, Pt(32)
    run.font.color.rgb = RGBColor(0x20, 0x58, 0x3F)
    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.add_run('Plateforme data de bout en bout pour un e-commerce de matériel informatique').font.size = Pt(15)
    doc.add_paragraph()
    meta = doc.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta.add_run('Rapport de présentation de la plateforme\n').font.size = Pt(12)
    meta.add_run('Projet final du Bloc 1 — Mastère Data & GenAI Engineering, EFREI\n').font.size = Pt(11)
    meta.add_run('Hiba Hamid et Ayoub\n').font.size = Pt(11)
    meta.add_run(date(2026, 12, 16).strftime('%d/%m/%Y')).font.size = Pt(11)
    doc.add_page_break()

    # 1. Summary
    doc.add_heading('1. Résumé', level=1)
    doc.add_paragraph(
        'Market vend en ligne du matériel informatique. Ses chiffres arrivaient avec un jour de retard, ses bases '
        'étaient cloisonnées et la plateforme ne tenait pas les pics d\'activité. Nous avons construit une plateforme '
        'data complète, qui démarre sur une seule machine : une boutique et une administration branchées sur de vraies '
        'API, des commandes transactionnelles, un flux d\'événements temps réel, un lakehouse en quatre zones, une '
        'surveillance complète et un configurateur PC dont chaque compatibilité est prouvée par un graphe.')
    doc.add_paragraph('La règle suivie partout : rien n\'est affiché sans venir des bases, des API ou de Kafka, et '
                      'chaque optimisation est mesurée avant et après, avec un script rejouable.')
    table(doc, ['Indicateur', 'Résultat mesuré'], [
        ('Services démarrés par Docker Compose', '44'),
        ('Chargement des factures (200 000 commandes)', '266,9 fois plus rapide'),
        ('Commandes simultanées à 50 clients', '8,9 fois plus par seconde ; jamais de stock négatif'),
        ('Black Friday, rafale de 49 requêtes/s', '98,1 % de réussite au lieu de 24 %'),
        ('Pannes provoquées sur 13 composants', '0 commande perdue sur 226'),
        ('Paiement → facture PDF → e-mail', f"{fr(invoices['steady']['payment_to_invoice_ready']['median_s'], 1)} s puis "
                                            f"{fr(mails['steady']['payment_to_email_sent']['median_s'], 1)} s (médianes)"),
        ('Configurateur PC', f"{builder['builds']} configurations, {builder['no_feasible_build']} refus expliqués, jamais au-dessus du budget"),
        ('Compatibilités affirmées sans preuve', '0 — chaque réponse porte sa requête Cypher rejouable'),
        ('Tests automatisés (dernière campagne)', '707 tests unitaires et d\'intégration + 46 tests de commerce, tous verts'),
    ], widths=(8, 8.5))
    doc.add_page_break()

    # 2. Need
    doc.add_heading('2. Le besoin', level=1)
    doc.add_paragraph('Le sujet demande une application à cinq écrans (vue d\'ensemble, commandes, catalogue, '
                      'logistique, observabilité) et une plateforme organisée en quatre volets :')
    table(doc, ['Volet', 'Attendu', 'Notre réponse'], [
        ('1. Stockage SQL et NoSQL', 'Bon moteur par usage, index mesurés, partitionnement, sauvegarde, ADR',
         'PostgreSQL, MongoDB, Neo4j ; triggers optimisés ; partitionnement décidé sur mesure'),
        ('2. Data Lake / Lakehouse', 'Zones raw → consumption sur MinIO, Delta, Spark, qualité, catalogue',
         'Delta sur MinIO, contrats de données, rejeu Kafka, batch à la demande, DuckDB'),
        ('3. Plateforme et API', 'Microservices, REST et GraphQL contract-first, passerelle, résilience, observabilité',
         '7 API, contrats OpenAPI et GraphQL vérifiés en CI, Traefik, Saga, Grafana'),
        ('4. Temps réel', 'Kafka, Spark Streaming, fenêtres, reprise après panne, alertes',
         'Paniers abandonnés, pics de commandes, factures et e-mails pilotés par événements'),
    ], widths=(3.5, 6, 7))

    # 3. Architecture
    doc.add_heading('3. Architecture', level=1)
    picture(doc, figures['architecture'], 'Figure 1 — Les couches de la plateforme.')
    table(doc, ['Brique', 'Rôle', 'Pourquoi ce choix'], [
        ('PostgreSQL', 'Commandes, stock, paiements, factures, colis', 'Exactitude de l\'argent et du stock : ACID et règles en base'),
        ('MongoDB', 'Catalogue publié', 'Fiches aux caractéristiques différentes par catégorie'),
        ('Neo4j', 'Compatibilités entre pièces (353 000 liens)', 'Les questions « qu\'est-ce qui va avec quoi » sont naturelles dans un graphe'),
        ('UnoPim', 'Rédaction et validation des fiches', 'La source de vérité du catalogue est un outil métier'),
        ('Kafka + outbox', 'Journal d\'événements', 'Découplage, aucun message perdu, rejeu possible'),
        ('Spark, Delta, MinIO', 'Lakehouse, streaming et batch', 'Écritures atomiques, historique, stockage séparé du calcul'),
        ('Redis', 'Cache, compteurs, verrous', 'Absorber les pics, PostgreSQL restant la référence'),
        ('Traefik, JWT', 'Entrée unique, identité, limites', 'Exigés par le sujet, configuration simple'),
        ('Prometheus, Grafana, Jaeger', 'Métriques, tableaux de bord, traces', 'Surveillance demandée par le sujet'),
        ('Ollama + Qwen', 'Assistant en langage naturel, local', 'IA locale demandée ; elle ne décide jamais'),
    ], widths=(3.5, 5.5, 7.5))
    doc.add_page_break()

    # 4. Work
    doc.add_heading('4. Ce qui a été réalisé', level=1)
    doc.add_heading('Le socle', level=2)
    doc.add_paragraph('Infrastructure Docker, migrations SQL vérifiées par empreinte, publication du catalogue UnoPim '
                      'vers MongoDB et Neo4j, API GraphQL, services Auth / Orders / Inventory / Payments avec Saga et '
                      'outbox, boutique et administration React, lakehouse Spark et Delta, API analytique, '
                      'surveillance et outils de restauration.')
    doc.add_heading('Le renforcement, étape par étape', level=2)
    table(doc, ['Étape', 'Problème', 'Résultat mesuré'], [
        ('1', 'Impossible de mesurer avec 72 commandes', '200 000 commandes, 1 953 produits dont 1 825 réels, scénario Black Friday'),
        ('2', 'Triggers en coût quadratique', 'Factures × 266,9 ; réservations × 4,8'),
        ('3', 'Codes promo', '5 000 essais sur un code limité à 1 000 : exactement 1 000'),
        ('4', 'Stock sous la foule', '× 8,9 commandes/s ; 500 acheteurs pour 10 unités : 10 ventes'),
        ('5, 5b', 'Logistique et frais de port absents', 'Colis contrôlés par la base, transporteur simulé, frais datés'),
        ('6', 'Effondrement au Black Friday', 'Rafale : 98,1 % de réussite au lieu de 24 %'),
        ('7, 8', 'Logistique invisible, paniers abandonnés', 'Tableaux de bord, alertes, sessions Spark de 30 min'),
        ('9', 'Partitionnement, retours', 'Partitionnement décidé sur mesure ; retours jusqu\'au remboursement'),
        ('11', 'Pas de photos', '978 vraies photos sous licence libre via le DAM'),
        ('12 à 16', 'Plateforme de données', 'Calcul à la demande, contrats de données, streaming 34 s → 0,25 s, rejeu Kafka identique'),
        ('17', 'Points uniques de défaillance', '13 composants arrêtés : 0 commande perdue'),
        ('18', 'Reverse ETL', 'Meilleures ventes du lake jusqu\'à la boutique en 32 s'),
        ('20, 21', 'Factures et e-mails absents', 'PDF en 2,4 s ; e-mail en 4,8 s ; un seul par paiement même rejoué'),
        ('22', 'Configurateur vide', 'Solveur sous budget, preuves Neo4j, résultat reproductible ; assistant Qwen'),
        ('23', 'IA non évaluée', f"Règles : {fr(holdout['rules']['field_accuracy'] * 100, 0)} % sur 20 phrases témoins ; l'IA ne fait que suggérer"),
        ('25', 'Preuve de non-invention', f"{proof['statuses'].get('VALIDATED', 0)} compatibilités prouvées, incompatible = 0 ligne, preuve en {fr(proof['neo4j_proof_seconds']['median'] * 1000, 0)} ms"),
        ('Finitions', 'Sécurité et exploitation', 'Limite par client, panneau du coût des triggers, arrêt propre de product-sync, 0 faille npm'),
    ], widths=(1.6, 5, 9.9))
    doc.add_page_break()

    # 5. Results
    doc.add_heading('5. Résultats mesurés', level=1)
    picture(doc, figures['gains'], 'Figure 2 — Facteurs de gain, chaque mesure rejouable par un script de docs/evidence.')
    picture(doc, figures['bf'], 'Figure 3 — Tenue de charge au scénario Black Friday (27 novembre).')
    doc.add_heading('L\'IA qui n\'invente rien', level=2)
    doc.add_paragraph('Sur 60 phrases annotées, les modèles laissés seuls inventent de 20 à 155 valeurs sur 300. '
                      'Nous en avons tiré la décision centrale : les règles lisent la demande, le solveur Python choisit '
                      'les pièces, Neo4j prouve chaque compatibilité, et l\'IA ne fait que suggérer et expliquer.')
    picture(doc, figures['ia'], 'Figure 4 — Inventions des trois modèles comparés (étape 23).')
    doc.add_paragraph('Chaque réponse de compatibilité est construite à partir des lignes d\'une requête Cypher fixe, '
                      'exécutée en lecture seule et renvoyée avec ses paramètres :')
    code = doc.add_paragraph()
    run = code.add_run("MATCH (a:Product {product_id: $from_id})-[r:COMPATIBLE {relation_type: $rule}]->"
                       "(b:Product {product_id: $to_id})\nWHERE r.validation_status = 'RULE_VALIDATED'\n"
                       "RETURN r.rule, r.rule_version, r.provenance, r.validated_at")
    run.font.name, run.font.size = 'Consolas', Pt(8.5)
    doc.add_paragraph('Une ligne : compatible. Aucune ligne : « non prouvé ». La même requête se rejoue dans la console '
                      'Neo4j ou par l\'API, qui refuse toute autre requête.')
    doc.add_page_break()

    # 6. Reliability and security
    doc.add_heading('6. Fiabilité et sécurité', level=1)
    bullets(doc, [
        ('Exactitude : ', 'transactions, règles en base, un test négatif par règle ; idempotence des commandes, factures et e-mails.'),
        ('Résilience : ', 'outbox, Saga reprise après crash, circuit breaker ; Kafka, MinIO, UnoPim ou l\'analytique peuvent tomber sans effet pour l\'acheteur.'),
        ('Sécurité : ', 'jetons JWT, rôles, limite d\'appels par client, secrets hors du dépôt, Neo4j interrogé en lecture seule, factures dans un bucket privé.'),
        ('Qualité : ', 'contrats d\'API et de données vérifiés en CI, 0 faille dans les dépendances du site, 707 + 46 tests verts.'),
        ('Observabilité : ', 'Prometheus, Grafana (dont le coût des triggers), alertes, traces Jaeger.'),
    ])

    # 7. Limits
    doc.add_heading('7. Limites et perspectives', level=1)
    bullets(doc, [
        'Mesures sur une seule machine : le niveau « stress » du Black Friday (245 requêtes/s) dépasse le générateur de charge.',
        'Paiements simulés ; e-mails capturés par Mailpit sans envoi réel.',
        'Version minimale du BIOS absente des fiches : jamais déclarée compatible.',
        'Assistant IA sur processeur : environ 20 s par réponse ; il répond aussi sans IA, en moins d\'une seconde.',
        'Perspectives : répliques des services critiques, carte graphique pour l\'IA, déploiement Kubernetes.',
    ])

    # 8. Annex
    doc.add_heading('8. Pour aller plus loin', level=1)
    table(doc, ['Document', 'Contenu'], [
        ('docs/DOSSIER-SOUTENANCE.md', 'Dossier de soutenance détaillé et questions probables du jury'),
        ('docs/evidence/RAPPORT.md', 'Rapport avant/après généré à partir des mesures'),
        ('docs/evidence/matrice-conformite.md', 'Couverture du sujet ligne par ligne'),
        ('docs/ADR/', '31 fiches de décision d\'architecture'),
        ('docs/evidence/GUIDE-SOUTENANCE.md', 'Déroulé de la démonstration et plan B'),
    ], widths=(6.5, 10))

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / 'Market-Hardware-Rapport.docx'
    doc.save(path)
    print(path)


if __name__ == '__main__':
    build()
