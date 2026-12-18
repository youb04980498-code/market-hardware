"""Builds the technical file (dossier technique) required by the brief: docs/rapport/Market-Hardware-Rapport.docx.

Structure of the brief's "Livrables attendus": context, argued target architecture, ADR per volet, technology
choices, difficulties met and trade-offs (15 to 25 pages). Figures and figures in tables come from the measurements
committed in docs/evidence/. Needs python-docx and matplotlib, which are not project dependencies (use a separate
virtual environment). The table of contents is refreshed and the PDF exported by Microsoft Word:
    python scripts/build-platform-report.py
    powershell -File scripts/export-report-pdf.ps1
"""
import json
import re
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'docs/evidence'
OUT = ROOT / 'docs/rapport'
FIG = OUT / 'figures'
INK, MUTED, BEFORE, AFTER, ACCENT = '#1f2a33', '#5b6770', '#d9822b', '#2563a8', '#20583f'
GREEN = RGBColor(0x20, 0x58, 0x3F)


def load(path):
    return json.loads((EVIDENCE / path).read_text(encoding='utf-8'))


def fr(value, digits=1):
    text = f'{value:,.{digits}f}'.replace(',', ' ').replace('.', ',')
    return text[:-2] if digits and text.endswith(',0') else text


# ------------------------------------------------------------------------------------------------------------ figures
def style(ax, title, xlabel=''):
    ax.set_title(title, loc='left', fontsize=12, color=INK, fontweight='bold', pad=12)
    ax.set_xlabel(xlabel, color=MUTED, fontsize=9)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    for side in ('left', 'bottom'):
        ax.spines[side].set_color('#c9cfd4')
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.grid(axis='x', color='#e6e9ec', linewidth=0.8)
    ax.set_axisbelow(True)


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    path = FIG / f'{name}.png'
    fig.savefig(path, dpi=200, bbox_inches='tight', facecolor='white')
    plt.close(fig)
    return path


def boxes_figure(name, layers, footer, size=(10, 5.6)):
    fig, ax = plt.subplots(figsize=size)
    top = max(y for y, _, _ in layers) + 8
    ax.set_xlim(0, 100)
    ax.set_ylim(0, top)
    ax.axis('off')
    for y, label, boxes in layers:
        ax.text(1, y + 3.2, label, fontsize=10, fontweight='bold', color=ACCENT, va='center')
        width = 80 / len(boxes)
        for i, text in enumerate(boxes):
            x = 19 + i * width
            ax.add_patch(plt.Rectangle((x, y), width - 1.2, 6.5, facecolor='#eef3f8', edgecolor='#9fb3c8', linewidth=0.9))
            ax.text(x + (width - 1.2) / 2, y + 3.25, text, ha='center', va='center', fontsize=7.2, color=INK,
                    linespacing=1.15)
    ordered = sorted(y for y, _, _ in layers)
    for low, high in zip(ordered, ordered[1:]):
        ax.annotate('', xy=(59, low + 7.3), xytext=(59, high - 0.8), arrowprops={'arrowstyle': '->', 'color': MUTED})
    if footer:
        ax.text(1, 1.5, footer, fontsize=8.5, color=MUTED)
    return save(fig, name)


def figure_architecture():
    return boxes_figure('architecture', [
        (52, 'Entrée', ['Navigateur\n(boutique, admin)', 'Traefik\nroutes /api et /api/v1, jetons, limites']),
        (41, 'Services', ['Auth', 'Orders\n+ Saga', 'Inventory', 'Payments', 'Catalogue\nGraphQL', 'Assistant\nPC', 'API\nanalytique']),
        (30, 'Stockage', ['PostgreSQL\n4 schémas', 'MongoDB\ncatalogue', 'Neo4j\ncompatibilités', 'Redis', 'UnoPim\n(PIM)']),
        (19, 'Événements', ['Outbox → Kafka', 'Factures PDF', 'E-mails\n(Mailpit)', 'Spark\nstreaming']),
        (8, 'Analytique', ['MinIO + Delta\n4 zones', 'Batch\nà la demande', 'DuckDB', 'Reverse ETL']),
    ], 'Surveillance transversale : Prometheus, Grafana, Alertmanager, OpenTelemetry et Jaeger.')


def figure_lakehouse():
    return boxes_figure('lakehouse', [
        (41, 'Sources', ['Kafka : commandes,\npaiements, colis, clics', 'Export SQL en lecture\nseule (instantané)', 'Catalogue publié\n(GraphQL)']),
        (30, 'raw', ['Événements bruts Delta\n(identité de transport conservée)', 'Instantanés source\n(adresse e-mail pseudonymisée)']),
        (19, 'staging / curated', ['Contrôles de qualité\n(doublons, valeurs, rejets mis de côté)', 'Tables propres et rapprochées\n(0 écart avec la source)']),
        (8, 'consumption', ['Publication versionnée\nmarket_analytics', 'API analytique', 'DuckDB', 'Reverse ETL → PIM']),
    ], 'Stockage MinIO ; calcul Spark (streaming permanent, batch à la demande) ; un compte MinIO limité par moteur.',
        size=(10, 4.6))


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
    style(ax, 'Gains mesurés avant / après (échelle logarithmique)', "facteur d'amélioration")
    ax.set_xlim(1, 1500)
    ax.set_xticks([1, 10, 100, 1000], ['× 1', '× 10', '× 100', '× 1 000'])
    return save(fig, 'gains')


def paired(name, title, xlabel, rows, legend=('Avant', 'Après'), unit='', xmax=None, digits=1):
    fig, ax = plt.subplots(figsize=(9, 0.9 + 0.95 * len(rows)))
    y = range(len(rows))
    ax.barh([i + 0.2 for i in y], [r[1] for r in rows], height=0.38, color=BEFORE, label=legend[0])
    ax.barh([i - 0.2 for i in y], [r[2] for r in rows], height=0.38, color=AFTER, label=legend[1])
    peak = max(max(r[1], r[2]) for r in rows)
    for i, (_, before, after) in enumerate(rows):
        ax.text(before + peak * 0.01, i + 0.2, f'{fr(before, digits)}{unit}', va='center', fontsize=9, color=INK)
        ax.text(after + peak * 0.01, i - 0.2, f'{fr(after, digits)}{unit}', va='center', fontsize=9, color=INK)
    ax.set_yticks(list(y), [r[0] for r in rows])
    ax.set_xlim(0, xmax or peak * 1.18)
    ax.legend(frameon=False, fontsize=9, loc='lower right', bbox_to_anchor=(1, 1.0), ncol=2)
    style(ax, title, xlabel)
    return save(fig, name)


def figure_black_friday():
    return paired('black-friday', 'Black Friday : requêtes réussies (étape 6)', 'pour cent des requêtes',
                  [('Nominal (27 req/s)', 85.9, 99.9), ('Rafale (49 req/s)', 24.0, 98.1)], unit=' %', xmax=115)


def figure_stock():
    return paired('stock', 'Commandes réservées par seconde à 50 clients (étape 4)', 'commandes par seconde',
                  [('50 clients simultanés', 28, 249.2)], digits=1)


def figure_inventions():
    bench = load('etape23-banc-assistant/results-before.json')
    rows = [(name, m['llm_raw']['inventions'], m['llm_grounded']['inventions']) for name, m in bench['models'].items()]
    return paired('inventions-ia', "Valeurs inventées par l'IA sur 60 phrases (300 valeurs)", 'valeurs inventées', rows,
                  legend=('Réponse brute du modèle', 'Après le garde-fou'), digits=0)


def figure_spof():
    data = [('traefik', 0), ('catalog-graphql', 0), ('inventory', 0), ('mongo', 92), ('neo4j', 100), ('redis', 100),
            ('payments', 100), ('outbox-publisher', 100), ('kafka', 100), ('minio', 100), ('unopim', 100),
            ('analytics', 100), ('analytics-worker', 100)]
    fig, ax = plt.subplots(figsize=(9, 4.2))
    colors = [BEFORE if v < 50 else AFTER for _, v in data]
    ax.barh([d[0] for d in data][::-1], [d[1] for d in data][::-1], color=colors[::-1], height=0.6)
    for i, (_, v) in enumerate(data[::-1]):
        ax.text(v + 1, i, f'{v} %', va='center', fontsize=8.5, color=INK)
    ax.set_xlim(0, 112)
    style(ax, 'Commandes réussies pendant la panne de chaque composant (étape 17)', 'pour cent des commandes')
    return save(fig, 'spof')


# ----------------------------------------------------------------------------------------------------------- document
def shade(cell, color):
    properties = cell._tc.get_or_add_tcPr()
    fill = OxmlElement('w:shd')
    fill.set(qn('w:val'), 'clear')
    fill.set(qn('w:color'), 'auto')
    fill.set(qn('w:fill'), color)
    properties.append(fill)


class Report:
    def __init__(self):
        self.doc = Document()
        self.figures = 0
        section = self.doc.sections[0]
        for side in ('left_margin', 'right_margin'):
            setattr(section, side, Cm(2.2))
        section.top_margin = section.bottom_margin = Cm(2)
        base = self.doc.styles['Normal']
        base.font.name = 'Calibri'
        base.font.size = Pt(10.5)
        base.paragraph_format.space_after = Pt(5)
        for level, size in ((1, 16), (2, 12.5), (3, 11)):
            heading = self.doc.styles[f'Heading {level}']
            heading.font.name = 'Calibri'
            heading.font.size = Pt(size)
            heading.font.color.rgb = GREEN
        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        footer.add_run('Market Hardware — dossier technique · page ').font.size = Pt(8)
        self.field(footer, 'PAGE')

    @staticmethod
    def field(paragraph, code):
        run = paragraph.add_run()
        run.font.size = Pt(8)
        for kind, text in (('begin', None), (None, code), ('separate', None), ('end', None)):
            if kind:
                element = OxmlElement('w:fldChar')
                element.set(qn('w:fldCharType'), kind)
            else:
                element = OxmlElement('w:instrText')
                element.set(qn('xml:space'), 'preserve')
                element.text = text
            run._r.append(element)

    def h(self, text, level=1):
        self.doc.add_heading(text, level=level)

    def p(self, text, bold_prefix=None):
        paragraph = self.doc.add_paragraph()
        if bold_prefix:
            paragraph.add_run(bold_prefix).bold = True
        paragraph.add_run(text)
        paragraph.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        return paragraph

    def bullets(self, items):
        for item in items:
            paragraph = self.doc.add_paragraph(style='List Bullet')
            if isinstance(item, tuple):
                paragraph.add_run(item[0]).bold = True
                paragraph.add_run(item[1])
            else:
                paragraph.add_run(item)

    def table(self, header, rows, widths=None, size=8.5):
        grid = self.doc.add_table(rows=1, cols=len(header))
        grid.style = 'Table Grid'
        grid.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, text in enumerate(header):
            cell = grid.rows[0].cells[i]
            run = cell.paragraphs[0].add_run(text)
            run.bold, run.font.size = True, Pt(size)
            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            shade(cell, '20583F')
        for index, values in enumerate(rows):
            cells = grid.add_row().cells
            for i, text in enumerate(values):
                run = cells[i].paragraphs[0].add_run(str(text))
                run.font.size = Pt(size)
                if index % 2:
                    shade(cells[i], 'F2F5F3')
        if widths:
            for row in grid.rows:
                for i, width in enumerate(widths):
                    row.cells[i].width = Cm(width)
        self.doc.add_paragraph()

    def picture(self, path, caption, width=16):
        self.figures += 1
        self.doc.add_picture(str(path), width=Cm(width))
        self.doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        note = self.doc.add_paragraph(f'Figure {self.figures} — {caption}')
        note.alignment = WD_ALIGN_PARAGRAPH.CENTER
        note.runs[0].italic = True
        note.runs[0].font.size = Pt(9)
        note.runs[0].font.color.rgb = RGBColor(0x5B, 0x67, 0x70)

    def code(self, text):
        paragraph = self.doc.add_paragraph()
        run = paragraph.add_run(text)
        run.font.name, run.font.size = 'Consolas', Pt(8.5)
        paragraph.paragraph_format.left_indent = Cm(0.6)

    def page_break(self):
        self.doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def adr_list():
    rows = []
    for path in sorted((ROOT / 'docs/ADR').glob('0*.md')):
        title = path.read_text(encoding='utf-8').splitlines()[0].lstrip('# ').strip()
        number, _, name = re.split(r'\s*:\s*', title, maxsplit=1)[0], None, re.split(r'\s*:\s*', title, maxsplit=1)[-1]
        rows.append((number.replace('ADR ', ''), name))
    return rows


def tables_by_schema():
    found = {}
    for path in sorted((ROOT / 'data/migrations/postgres').glob('*.sql')):
        for match in re.finditer(r'^CREATE TABLE (\w+)\.(\w+)', path.read_text(encoding='utf-8'), re.MULTILINE):
            found.setdefault(match.group(1), [])
            if match.group(2) not in found[match.group(1)]:
                found[match.group(1)].append(match.group(2))
    return found


def build():
    fig = {'architecture': figure_architecture(), 'lakehouse': figure_lakehouse(), 'gains': figure_gains(),
           'bf': figure_black_friday(), 'stock': figure_stock(), 'ia': figure_inventions(), 'spof': figure_spof()}
    invoices, mails = load('etape20-factures/run.json'), load('etape21-e-mails/run.json')
    builder, proof = load('etape22-pc-builder/run.json'), load('etape25-preuve-neo4j/run.json')
    holdout = load('etape23-banc-assistant/rules-holdout.json')
    r = Report()
    doc = r.doc

    # Title page
    for _ in range(5):
        doc.add_paragraph()
    for text, size, bold in (('Market Hardware', 34, True),
                             ('Plateforme data de bout en bout pour un e-commerce de matériel informatique', 15, False),
                             ('', 10, False), ('DOSSIER TECHNIQUE', 13, True),
                             ('Projet final du Bloc 1 — Fondations techniques', 11, False),
                             ('Mastère Spécialisé Data & Generative AI Engineering — EFREI', 11, False), ('', 10, False),
                             ('Équipe Market Hardware', 11, False), (date(2026, 12, 16).strftime('%d/%m/%Y'), 11, False)):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        run.font.size, run.bold = Pt(size), bold
        if size >= 30:
            run.font.color.rgb = GREEN
    r.page_break()
    r.h('Sommaire')
    r.field(doc.add_paragraph(), 'TOC \\o "1-2" \\h \\z \\u')
    r.p('(Le sommaire est mis à jour automatiquement à l\'export PDF.)').runs[0].italic = True
    r.page_break()

    # 1. Context
    r.h('1. Contexte et objectifs')
    r.p('Market est un acteur fictif du commerce en ligne, spécialisé dans le matériel informatique. Sa plateforme '
        'actuelle repose sur des bases cloisonnées par domaine, un reporting calculé une fois par jour et aucune vision '
        'en temps réel. La direction data nous a confié, en tant qu\'équipe de data engineering, la conception et la '
        'réalisation d\'une nouvelle plateforme capable de :')
    r.bullets(['unifier le stockage transactionnel et analytique de tous les domaines métier ;',
               'exposer les données et les fonctions aux équipes internes par des API documentées ;',
               'détecter et réagir presque en temps réel aux événements critiques (rupture de stock, échec de paiement, '
               'panier abandonné) ;',
               'absorber les pics d\'activité, en particulier le Black Friday, sans dégradation du service.'])
    r.p('L\'application cible compte cinq écrans pour l\'équipe de Market : vue d\'ensemble, commandes, catalogue, '
        'logistique et observabilité. Le projet est organisé en quatre volets, un par module du semestre : stockage SQL '
        'et NoSQL, data lake et lakehouse, plateforme et API, traitement temps réel. Le jury vérifie que tout ce qui est '
        'affiché vient réellement des bases, des API et du flux Kafka.')
    r.h('Contraintes et périmètre', 2)
    r.bullets([('Exécution locale : ', 'toute la plateforme démarre sur un poste Windows avec Docker Desktop (16 Go de '
                'mémoire allouée), en une seule commande documentée dans le README.'),
               ('Données réalistes : ', '1 953 produits dont 1 825 réels (jeu public de matériel informatique), '
                '200 000 commandes sur un an, 25 000 clients et un scénario Black Friday au 27 novembre.'),
               ('Paiements et transporteur simulés : ', 'aucun prestataire réel n\'est appelé ; les e-mails sont '
                'capturés par Mailpit.'),
               ('Organisation : ', 'le socle (infrastructure, bases, services, boutique, lakehouse, '
                'surveillance) a été construit d\'abord ; la plateforme a ensuite été renforcée en 25 étapes mesurées (Black Friday, logistique, '
                'plateforme de données, factures, e-mails, configurateur PC et IA).')])
    r.h('Démarche', 2)
    r.p('Chaque évolution suit la même méthode : un problème mesuré, un plan, une solution, une mesure après, au moins un '
        'test négatif par règle métier et une fiche de décision (ADR). Les mesures sont enregistrées dans docs/evidence '
        'et rejouables par un script ; le rapport avant/après est généré à partir d\'elles.')

    # 2. Architecture
    r.page_break()
    r.h('2. Architecture cible argumentée')
    r.picture(fig['architecture'], 'les couches de la plateforme (44 services Docker Compose).')
    r.p('L\'architecture suit les cinq couches de l\'énoncé : sources, ingestion et streaming, stockage, services et API, '
        'consommateurs. Quatre principes la structurent :')
    r.bullets([('Chaque service possède ses données. ', 'Une seule base PostgreSQL, mais quatre schémas métier (auth, '
                'orders, inventory, payments) et un rôle de base par service : un service ne lit jamais les tables d\'un '
                'autre. La coordination passe par HTTP ou par des événements.'),
               ('Un événement n\'est jamais perdu. ', 'Chaque service écrit ses événements dans une table outbox dans la '
                'même transaction que la donnée métier ; un publieur les envoie à Kafka et ne les marque publiés '
                'qu\'après accusé de réception. Les consommateurs dédoublonnent par identifiant d\'événement.'),
               ('Le catalogue a une source de vérité métier. ', 'Les fiches sont rédigées et approuvées dans UnoPim (PIM), '
                'puis publiées par product-sync vers MongoDB et Neo4j ; la boutique ne lit que les versions approuvées.'),
               ('Le stockage est séparé du calcul. ', 'Les données analytiques restent dans MinIO au format Delta ; Spark '
                'et DuckDB ne tournent que pour calculer ou répondre.')])
    r.h('Parcours d\'une commande', 2)
    r.p('Le client valide son panier avec un jeton JWT vérifié par Traefik. Orders relit le prix publié au catalogue '
        '(le navigateur n\'envoie que des quantités), enregistre la commande et sa clé d\'idempotence, puis orchestre une '
        'Saga : réservation du stock, paiement, confirmation. Si le paiement échoue, le stock et le code promo sont '
        'rendus. La commande payée émet un événement : Inventory crée le colis, le worker de factures produit le PDF, '
        'le worker de notifications envoie l\'e-mail, et Spark met à jour les chiffres du jour.')
    r.h('Les cinq écrans et l\'origine de leurs chiffres', 2)
    r.table(['Écran', 'Ce qu\'il montre', 'D\'où viennent les données'], [
        ('1. Vue d\'ensemble', 'Commandes et chiffre d\'affaires du jour, panier moyen, ruptures, alertes en direct',
         'API analytique : publications calculées par Spark à partir de Kafka et d\'un export PostgreSQL en lecture seule'),
        ('2. Commandes', 'Commandes récentes, client, montant, statut, étapes de la Saga, facture',
         'API Orders et Payments (PostgreSQL, schémas orders et payments)'),
        ('3. Catalogue', 'Fiches, prix, caractéristiques, photos, compatibilités, stock',
         'GraphQL (MongoDB et Neo4j publiés depuis UnoPim) et API Inventory'),
        ('4. Logistique', 'Entrepôts et remplissage, colis, retards, retours',
         'API Inventory (PostgreSQL) et alertes Spark (« payée non expédiée », « livraison en retard »)'),
        ('5. Observabilité', 'Santé, temps de réponse, erreurs, débit et lag de chaque service',
         'Prometheus et Grafana, traces Jaeger, journaux en base'),
    ], widths=(3, 6, 7.5))
    r.h('Architectures candidates écartées', 2)
    r.table(['Option', 'Pourquoi elle n\'a pas été retenue'], [
        ('Monolithe unique', 'Plus simple à démarrer, mais une panne ou une montée en charge touche tout ; le sujet '
         'demande au moins trois services avec leurs propres données.'),
        ('Une base par service (plusieurs serveurs PostgreSQL)', 'Isolation physique plus forte, mais coût mémoire trop '
         'élevé sur une seule machine ; l\'isolation logique par schéma et par rôle donne la même garantie d\'accès.'),
        ('Appels synchrones entre tous les services', 'Couplage fort : la facture ou l\'e-mail bloquerait le paiement. '
         'Les effets secondaires passent par Kafka.'),
        ('Kong ou NGINX comme passerelle', 'Possibles ; Traefik se configure à partir de Docker et d\'un fichier, et '
         'fournit les limites d\'appels nécessaires.'),
        ('Apache Iceberg au lieu de Delta', 'Équivalent fonctionnel ; Delta s\'intègre plus directement à Spark 3.5 '
         'utilisé pour le streaming et le batch.'),
        ('Apache Flink au lieu de Spark Streaming', 'Latence plus faible, mais un second moteur à maîtriser ; Spark sert '
         'déjà au batch.'),
    ], widths=(5, 11.5))

    # 3. Volet 1
    r.page_break()
    r.h('3. Volet 1 — Stockage des données (SQL et NoSQL)')
    r.p('Décision (ADR 0007) : un moteur par usage, choisi selon le besoin de cohérence. Pour l\'argent et le stock, '
        'les données doivent toujours être exactes (cohérence forte, ACID) ; le catalogue et les compatibilités '
        'tolèrent un court délai de publication.')
    r.table(['Moteur', 'Données', 'Justification'], [
        ('PostgreSQL 16', 'Clients, commandes, stock, réservations, paiements, factures, colis, retours, codes promo',
         'Transactions ACID, contraintes et triggers métier, contrôle d\'accès par schéma et par rôle'),
        ('MongoDB', 'Catalogue publié (une fiche par produit et par version)', 'Caractéristiques différentes selon la '
         'catégorie (socket, VRAM, puissance…) : un schéma souple évite des centaines de colonnes vides'),
        ('Neo4j', '353 000 relations de compatibilité validées entre pièces', 'Les questions « qu\'est-ce qui va avec '
         'quoi » sont des parcours de graphe ; chaque relation porte sa règle, sa version et sa provenance'),
        ('Redis', 'Cache du catalogue, compteur de stock rapide, verrous', 'Absorber les pics ; PostgreSQL reste la référence'),
    ], widths=(2.6, 6.2, 7.7))
    r.h('Modèle de données', 2)
    schemas = tables_by_schema()
    r.table(['Schéma', 'Tables'], [(name, ', '.join(tables)) for name, tables in schemas.items()], widths=(2.6, 13.9))
    r.p('Le lien entre bases passe par des identifiants stables (product_id, order_id), vérifiés par le code et non par '
        'des clés étrangères entre services. Les montants sont en centimes entiers, les dates en UTC. Les migrations sont '
        'versionnées et vérifiées par empreinte : une migration appliquée ne peut plus être modifiée, toute évolution est '
        'une nouvelle migration additive (27 migrations au total).')
    r.h('Intégrité, index et partitionnement', 2)
    r.bullets([('Règles en base : ', 'total de commande = lignes − remise + frais de port, stock jamais négatif, machine à '
                'états des colis, quantités retournées ≤ livrées, une facture par paiement. Chaque règle a un test négatif.'),
               ('Index mesurés (ADR 0011, 0016) : ', 'le contrôle des factures relisait toute la table à chaque ligne ; '
                'après correction, le chargement de 189 588 factures passe d\'un abandon après 35 minutes à 26 secondes '
                '(× 266,9). Les plans EXPLAIN (ANALYZE, BUFFERS) avant et après sont conservés.'),
               ('Partitionnement décidé sur mesure (ADR 0018) : ', 'chaque table candidate a été copiée en version normale '
                'et partitionnée. Partitionner orders aurait rendu la recherche par numéro 12 fois plus lente ; seuls les '
                'journaux techniques sont partitionnés par jour (purge 7 fois plus rapide, 270 fois moins de journal '
                'd\'écriture).'),
               ('Sauvegarde et restauration (ADR 0006) : ', 'scripts de sauvegarde de PostgreSQL, MongoDB, Neo4j et MinIO, '
                'et restauration testée sur des cibles isolées, sans écraser les bases en service.')])

    # 4. Volet 2
    r.page_break()
    r.h('4. Volet 2 — Data lake et lakehouse')
    r.picture(fig['lakehouse'], 'zones du lakehouse et passage d\'une zone à l\'autre.', width=15.5)
    r.bullets([('Stockage et format (ADR 0005) : ', 'MinIO (compatible S3) et tables Delta : écritures atomiques, '
                'historique des versions et retour à une version antérieure.'),
               ('Passage de zone : ', 'raw reçoit les événements tels quels ; staging remplace l\'adresse e-mail par un '
                'code (HMAC) et applique les contrôles de qualité (doublons, valeurs vides ou hors bornes) en mettant les '
                'rejets de côté ; curated ne contient que des tables rapprochées avec la source (0 écart exigé) ; '
                'consumption publie une version datée que lit l\'API analytique.'),
               ('Catalogue et contrats de données (ADR 0022) : ', 'quatre produits de données ont un propriétaire, des '
                'garanties chiffrées (fraîcheur, complétude, unicité) et une politique de version vérifiée par la CI. La '
                'première mesure a révélé que seuls 5,91 % du chiffre d\'affaires étaient classés par catégorie ; '
                '99,25 % après correction.'),
               ('Stockage séparé du calcul (ADR 0021) : ', 'le recalcul complet tourne dans un conteneur à la demande '
                '(237 s au volume complet, 0 Mo au repos au lieu de 2,5 Go réservés) ; DuckDB répond sur les mêmes tables '
                'en environ 5 s avec 100 Mo et un compte en lecture seule.'),
               ('Rejeu du journal Kafka (ADR 0023) : ', '68 279 événements relus depuis l\'offset 0 avec le code du '
                'streaming, sur un espace jetable : tables identiques ligne à ligne au lake (architecture Kappa).'),
               ('Reverse ETL (ADR 0025) : ', 'les meilleures ventes calculées dans le lake sont renvoyées au PIM comme '
                'révisions approuvées, puis affichées en boutique en environ 32 s.')])

    # 5. Volet 3
    r.page_break()
    r.h('5. Volet 3 — Plateforme scalable et API')
    r.table(['Service', 'Rôle', 'Données', 'Interface'], [
        ('auth', 'Comptes, rôles, sessions, jetons', 'schéma auth', 'REST'),
        ('orders', 'Paniers, commandes, Saga, codes promo, frais de port', 'schéma orders', 'REST'),
        ('inventory', 'Entrepôts, stock, réservations, colis, retours', 'schéma inventory', 'REST'),
        ('payments', 'Paiements simulés, remboursements, factures', 'schéma payments', 'REST'),
        ('catalog-graphql', 'Catalogue publié, compatibilités', 'MongoDB, Neo4j', 'GraphQL'),
        ('analytics', 'Chiffres du jour, alertes, rapports', 'market_analytics', 'REST'),
        ('ai-assistant', 'Configurateur PC, assistant, preuves Neo4j', 'aucune (lecture des autres)', 'REST'),
        ('workers', 'Saga, outbox, factures, e-mails, synchronisation du catalogue, purge des journaux', '—', 'Kafka, HTTP'),
    ], widths=(2.8, 6.4, 3.8, 2.4))
    r.bullets([('Contract-first et versionnement : ', 'les contrats OpenAPI et GraphQL sont exportés et comparés au code '
                'à chaque commit (scripts/check-contracts.py) ; les API répondent sous /api/<service> et /api/v1/<service> ; '
                'les topics Kafka sont versionnés (market.orders.v1…).'),
               ('Passerelle Traefik : ', 'point d\'entrée unique, vérification des jetons par les services, limite globale '
                'de 100 requêtes/s et limite par client de 10 écritures/s sur les commandes.'),
               ('Résilience (ADR 0003) : ', 'délais d\'attente sur chaque appel, nouvelles tentatives bornées, disjoncteur '
                'par dépendance, Saga reprise après crash avec compensation, idempotence des commandes, paiements, '
                'factures et e-mails ; file d\'attente virtuelle au paiement en cas d\'affluence (429 et Retry-After).'),
               ('Observabilité (ADR 0006, 0016) : ', 'métriques Prometheus de chaque service et des bases, tableaux de bord '
                'Grafana (santé, commerce, logistique, streaming, coût des triggers), alertes Alertmanager, traces '
                'OpenTelemetry dans Jaeger, journaux structurés en base avec identifiant de corrélation.')])
    r.h('Tenue de charge et points uniques de défaillance', 2)
    r.picture(fig['bf'], 'tenue de charge au scénario Black Friday (ADR 0015).', width=15)
    r.p('Au niveau nominal, le catalogue saturait (503) et la médiane dépassait 5 s. Après pool de connexions, cache '
        'des jetons, cache Redis du catalogue, processus multiples et file d\'attente du paiement, 99,9 % des requêtes '
        'réussissent au niveau nominal et 98,1 % en rafale, avec une médiane de 79 ms.')
    r.picture(fig['spof'], 'treize composants arrêtés tour à tour pendant 60 s (ADR 0024) : 0 commande perdue sur 226.',
              width=15)

    # 6. Volet 4
    r.page_break()
    r.h('6. Volet 4 — Traitement temps réel')
    r.table(['Topic Kafka', 'Contenu', 'Consommateurs'], [
        ('market.orders.v1', 'Création, confirmation, échec, expédition, livraison', 'Spark (chiffres, pics de commandes)'),
        ('market.payments.v1', 'Paiements, remboursements, invoice.ready', 'Spark, worker de factures, worker d\'e-mails'),
        ('market.inventory.v1', 'Réservations, engagements, colis', 'Spark (logistique)'),
        ('market.clickstream.v1', 'Vues produit, ajouts et retraits du panier, début de paiement', 'Spark (sessions, paniers abandonnés)'),
    ], widths=(3.8, 6.8, 5.9))
    r.bullets([('Fenêtres et état : ', 'fenêtre de session de 30 minutes pour détecter un panier abandonné '
                '(alerte CART_ABANDONED et taux d\'abandon dans l\'admin) ; fenêtres de 10 minutes avec un watermark de '
                '10 minutes pour les pics de commandes.'),
               ('Reprise après panne : ', 'chaque requête Spark a son checkpoint ; un arrêt du worker en démonstration '
                'reprend exactement là où il s\'était arrêté.'),
               ('Garantie de traitement (arbitrage) : ', 'Kafka livre au moins une fois ; chaque consommateur dédoublonne '
                'par identifiant d\'événement et a des effets idempotents. Mesure : le même événement rejoué 10 fois '
                'produit une seule facture et un seul e-mail. Nous avons préféré cette garantie, vérifiable, à un '
                'exactly-once de bout en bout qui dépendrait de chaque système externe.'),
               ('Effets métier pilotés par événements : ', f"facture PDF en {fr(invoices['steady']['payment_to_invoice_ready']['median_s'], 1)} s "
                f"et e-mail en {fr(mails['steady']['payment_to_email_sent']['median_s'], 1)} s après le paiement (médianes), "
                'sans aucune perte quand le worker ou le serveur de mails est arrêté.'),
               ('Surveillance du flux : ', 'retard de lecture (lag) par groupe de consommateurs exporté vers Prometheus, '
                'débit, erreurs, fraîcheur des publications analytiques.'),
               ('Performance (étape 14) : ', 'règles appliquées au seul lot reçu et compactage des petits fichiers : une '
                'requête sur les clics passe de 34 s à 0,25 s, avec des tables identiques.')])
    r.h('Le temps réel là où il est utile', 2)
    r.table(['Rôle', 'Besoin', 'Notre choix'], [
        ('Paiement (compte technique)', 'Très fort : savoir avant la fin de la commande', 'Saga synchrone pour le '
         'paiement ; factures et e-mails pilotés par événements en quelques secondes'),
        ('Exploitation (admin)', 'Fort : savoir qu\'un service est dégradé', 'Métriques toutes les 15 s, alertes, '
         'tableau de bord de santé, lag Kafka'),
        ('Logistique', 'Fort : rupture ou retard avant qu\'il soit trop tard', 'Alertes « payée non expédiée » et '
         '« livraison en retard », remplissage des entrepôts'),
        ('Analyste', 'Moyen : chiffres du jour, paniers abandonnés', 'Micro-lots Spark, sessions de 30 min, cache de l\'API'),
        ('Gestion du catalogue', 'Faible : prix pris en compte en moins d\'une minute', 'Pas de streaming : publication '
         'toutes les 15 s par product-sync (arbitrage assumé)'),
    ], widths=(3.8, 5.4, 7.3))

    # 7. Security
    r.page_break()
    r.h('7. Sécurité, authentification et rôles')
    r.bullets([('Authentification : ', 'connexion par identifiant et mot de passe haché (Argon2) ; jeton d\'accès JWT '
                'signé de 15 minutes gardé en mémoire dans le navigateur, jeton de renouvellement dans un cookie protégé.'),
               ('Autorisation : ', 'chaque service vérifie le jeton auprès d\'Auth, puis le rôle avec un contrôle réutilisable '
                '(require_staff) ; 401 si l\'appelant n\'est pas identifié, 403 s\'il n\'a pas le droit. Chaque refus est '
                'enregistré dans les journaux avec la date, la route et l\'identifiant de corrélation.'),
               ('Comptes techniques : ', 'les services s\'appellent avec un jeton interne signé, et chaque route interne '
                'n\'accepte qu\'une liste d\'appelants (par exemple, seul Payments peut lire le contact d\'un client).'),
               ('Moindre droit dans les données : ', 'un rôle PostgreSQL par service, Neo4j interrogé en mode lecture '
                'seule par l\'assistant, un compte MinIO limité par moteur, factures dans un bucket privé.'),
               ('Secrets : ', 'dans un fichier .env jamais versionné ; un contrôle à chaque commit cherche des secrets '
                'dans le dépôt.')])
    r.table(['Action', 'Client', 'Personnel (staff)', 'Administrateur', 'Compte technique'], [
        ('Lire le catalogue (GraphQL)', 'L', 'L', 'L', 'L'),
        ('Passer une commande, lire ses commandes', 'E (les siennes)', 'L (toutes)', 'L (toutes)', 'E (Saga)'),
        ('Télécharger une facture', 'L (les siennes)', 'L', 'L', '—'),
        ('Demander un retour', 'E (les siens)', 'E (décision)', 'E (décision)', '—'),
        ('Gérer stock, entrepôts, colis', '—', 'E', 'E', 'E (réservation)'),
        ('Créer des codes promo, rembourser', '—', 'E', 'E', '—'),
        ('Tableaux de bord analytiques, alertes', '—', 'L', 'L', '—'),
        ('Configurateur PC et preuves Neo4j', 'L', 'L', 'L', '—'),
        ('Administration (Grafana, UnoPim)', '—', '—', 'E', '—'),
    ], widths=(5.4, 2.6, 3, 2.8, 2.7))
    r.p('L = lecture, E = écriture, — = refusé (403). Arbitrage : l\'énoncé propose cinq rôles (admin, catalog_manager, '
        'analyst, logistics, service_account). Nous en avons trois pour les personnes, plus les comptes techniques, car le '
        'catalogue est géré dans UnoPim avec ses propres rôles et que l\'équipe staff couvre logistique et analyse dans '
        'l\'administration. Ajouter analyst et logistics consisterait à découper le rôle staff, sans changer le mécanisme.')

    # 8. PC builder & AI
    r.page_break()
    r.h('8. Configurateur PC et assistant IA')
    r.p('Le cahier des charges demande un configurateur capable de composer un PC complet, compatible, disponible et '
        'sous budget, avec un assistant en langage naturel basé sur le graphe — et une IA qui n\'invente rien.')
    r.bullets([('Solveur déterministe (ADR 0028) : ', 'Python pur ; prix publiés, stock réel par entrepôt, liens Neo4j '
                f"validés ; jamais de dépassement du budget et le même résultat à chaque appel ({builder['builds']} "
                f"configurations et {builder['no_feasible_build']} refus expliqués sur {builder['requests']} demandes, "
                f"{fr(builder['first_call_s']['median'], 2)} s en médiane). Une contrainte sans preuve est « inconnue », "
                'jamais « compatible » : la version du BIOS, absente des fiches, n\'est jamais déclarée validée.'),
               ('Assistant (ADR 0029, 0030) : ', 'Qwen 2.5 (1,5 milliard de paramètres) tourne en local avec Ollama. Un '
                'banc de 60 phrases annotées et de 20 phrases témoins a montré que les modèles inventent seuls de 20 à 155 '
                'valeurs sur 300 : les règles lisent donc la demande, l\'IA ne fait que suggérer (confirmation du client) '
                f"et expliquer sans recevoir aucun prix. Règles : {fr(holdout['rules']['field_accuracy'] * 100, 0)} % sur "
                'les phrases témoins.'),
               ('Preuve rejouable (ADR 0031) : ', 'toute question de compatibilité est tranchée par une requête Cypher fixe, '
                'en lecture seule, renvoyée avec ses paramètres et ses lignes ; une ligne signifie « compatible », aucune '
                f"ligne « non prouvé ». {proof['statuses'].get('VALIDATED', 0)} compatibilités prouvées, paire incompatible "
                f"à 0 ligne, {fr(proof['neo4j_proof_seconds']['median'] * 1000, 0)} ms par preuve.")])
    r.picture(fig['ia'], 'inventions des trois modèles comparés, avant et après le garde-fou (ADR 0030).', width=15)
    r.code("MATCH (a:Product {product_id: $from_id})-[r:COMPATIBLE {relation_type: $rule}]->(b:Product {product_id: $to_id})\n"
           "WHERE r.validation_status = 'RULE_VALIDATED' AND a.active = true AND b.active = true\n"
           "RETURN r.rule, r.rule_version, r.provenance, r.validated_at, r.from_publication_version, r.to_publication_version")

    # 9. Difficulties
    r.page_break()
    r.h('9. Difficultés rencontrées et arbitrages')
    r.p('Cette partie rassemble les problèmes réels rencontrés, la façon dont ils ont été diagnostiqués et les choix '
        'faits, y compris les solutions écartées après mesure.')
    r.table(['Difficulté', 'Diagnostic', 'Arbitrage retenu'], [
        ('Chargement des factures interminable', 'Le trigger de contrôle relisait toute la table à chaque ligne (coût quadratique)',
         'Contrôle ciblé sur les lignes touchées : × 266,9'),
        ('Commandes sérialisées par entrepôt', 'Chaque réservation verrouillait l\'entrepôt entier pour vérifier sa capacité',
         'Compteur tenu à jour, verrou seulement si la charge augmente : × 8,9 commandes/s'),
        ('Catalogue saturé au Black Friday', 'Une connexion PostgreSQL par requête, un appel à Auth par requête',
         'Pool de connexions, cache des jetons, cache Redis ; PgBouncer et répliques Docker mesurés puis écartés'),
        ('Partitionner les commandes ?', 'Mesure sur copie partitionnée : recherche par numéro 12 fois plus lente',
         'Ne partitionner que les journaux techniques'),
        ('API analytique tuée en boucle', 'Découvert pendant les pannes provoquées : chargement du document à chaque requête',
         'Document gardé en mémoire par publication, limite mémoire de 1 Go'),
        ('Journal Kafka hors du volume persistant', 'Rejeu impossible au-delà de 7 jours, perte à chaque recréation',
         'Migration vérifiée par MD5 (389 fichiers), rétention illimitée des topics métier'),
        ('Chiffre d\'affaires mal classé', 'Le contrat de données a mesuré 5,91 % de CA classé (catalogue lu sur une seule page)',
         'Lecture paginée complète : 99,25 %'),
        ('Streaming de plus en plus lent', 'Chaque micro-lot relisait toute la table brute ; milliers de petits fichiers',
         'Règles par lot et compactage : 34 s → 0,25 s'),
        ('IA qui invente des contraintes', 'Banc d\'essai : 20 à 155 valeurs inventées sur 300 selon le modèle',
         'Règles d\'abord, IA réduite aux suggestions et explications ; preuve Cypher pour la compatibilité'),
        ('Verrou de product-sync gardé 5 minutes', 'Le worker n\'interceptait pas l\'arrêt et était tué en plein cycle',
         'Arrêt propre entre deux produits : 2 s, verrou rendu ; tests de prix du PIM de nouveau verts'),
        ('Mémoire de la machine', 'Docker arrêté avec trois modèles d\'IA chargés à côté de la plateforme',
         'Ollama dans un profil optionnel limité à 4 Go ; mesures des modèles une à une'),
        ('Corrélation perdue sur les factures', 'Un test existant exigeait le même identifiant pour tous les événements d\'une commande',
         'invoice.ready reprend la corrélation du paiement et désigne sa cause'),
    ], widths=(3.8, 6.3, 6.4), size=8)

    # 10. Quality
    r.page_break()
    r.h('10. Qualité, tests et preuves')
    r.picture(fig['gains'], 'facteurs de gain mesurés, chacun rejouable par un script de docs/evidence.', width=15.5)
    r.bullets([('Intégration continue : ', 'à chaque commit, analyse du code Python (ruff), tests unitaires, comparaison '
                'des contrats d\'API et de données, recherche de secrets, inventaire des points de défaillance, tests, '
                'analyse et construction du site, audit des dépendances (0 faille).'),
               ('Dernière campagne complète : ', '707 tests unitaires et d\'intégration et 46 tests de commerce, dont les '
                '15 injections de pannes (refus de paiement, délais, crash du worker de Saga après réservation, paiement '
                'ou finalisation, indisponibilité de Kafka) : tous verts.'),
               ('Tests négatifs : ', 'chaque règle métier en base a un test qui prouve qu\'elle refuse le cas interdit.'),
               ('Preuves : ', 'chaque mesure est enregistrée en JSON dans docs/evidence avec son script ; RAPPORT.md et les '
                'graphiques sont générés à partir de ces fichiers.')])
    r.picture(fig['stock'], '500 acheteurs simultanés pour 10 unités : exactement 10 ventes, stock jamais négatif.', width=14)

    # 11. Demo
    r.h('11. Démonstration prévue en soutenance')
    r.table(['Durée', 'Démonstration', 'Ce qu\'elle prouve'], [
        ('3 min', 'Architecture et chiffres clés', 'Vue d\'ensemble, choix et mesures'),
        ('5 min', 'Commande avec code promo, suivi du colis jusqu\'à « livré », facture PDF et e-mail',
         'Saga, outbox, Kafka, événements temps réel, idempotence'),
        ('3 min', 'Alerte de livraison en retard et panier abandonné dans l\'admin', 'Cas d\'usage temps réel (volet 4)'),
        ('3 min', 'Lakehouse : clics qui arrivent, DuckDB, contrats de données, rejeu refusé vers la production',
         'Volet 2'),
        ('3 min', 'Panne de Kafka pendant des commandes, puis reprise ; 401 et 403', 'Résilience et sécurité'),
        ('4 min', 'Configurateur PC, preuve Cypher rejouée dans la console Neo4j, assistant', 'Graphe et IA sans invention'),
        ('4 min', 'Questions du jury', 'Arbitrages (partie 9)'),
    ], widths=(1.8, 8.4, 6.3))

    # 12. Limits
    r.h('12. Limites et perspectives')
    r.bullets(['Mesures sur une seule machine : le niveau « stress » du scénario (245 requêtes/s) dépasse la capacité du '
               'générateur de charge lui-même.',
               'Paiements et transporteur simulés ; e-mails capturés par Mailpit sans envoi réel.',
               'L\'exécution de l\'intégration continue sur GitHub n\'a pas été vérifiée ; les mêmes contrôles ont été passés '
               'en local avant chaque commit.',
               'Rôles applicatifs regroupés en trois (voir partie 7).',
               'Assistant IA sur processeur : environ 20 s par réponse avec le modèle ; moins d\'une seconde sans lui.',
               'Perspectives : répliques des services critiques (Traefik, catalogue, stock), déploiement Kubernetes, carte '
               'graphique pour l\'IA, découpage du rôle staff en analyst et logistics.'])

    # Annexes
    r.page_break()
    r.h('Annexe A — Fiches de décision (ADR)')
    r.table(['N°', 'Décision'], adr_list(), widths=(1.4, 15.1), size=8)
    r.h('Annexe B — Démarrage et démonstration')
    r.code('powershell -File scripts\\start-platform.ps1     # démarrage complet, données conservées\n'
           'powershell -File scripts\\verify-platform.ps1    # santé des services et des cibles Prometheus\n'
           'docker compose --profile ai up -d ollama          # assistant IA (optionnel)\n'
           '.\\scripts\\demo-jury.ps1 -Auto                     # démonstration commerce et logistique\n'
           '.\\scripts\\demo-data.ps1 -Auto                     # démonstration de la plateforme de données')
    r.table(['Interface', 'Adresse'], [
        ('Boutique et administration', 'http://localhost:8080/ et /admin'), ('Configurateur PC', 'http://localhost:8080/pc-builder'),
        ('Documentation des API', 'http://localhost:8080/api/<service>/docs'), ('Grafana', 'http://localhost:3000'),
        ('Traces Jaeger', 'http://localhost:16686'), ('Console Neo4j', 'http://localhost:7474'),
        ('E-mails (Mailpit)', 'http://localhost:8025'), ('PIM UnoPim', 'http://localhost:8000/admin'),
    ], widths=(6, 10.5))
    r.h('Annexe C — Documents du dépôt')
    r.table(['Document', 'Contenu'], [
        ('README.md', 'Installation, démarrage, accès'), ('docs/ARCHITECTURE.md', 'Services, schémas, flux'),
        ('contracts/', 'Contrats OpenAPI, GraphQL, événements Kafka et produits de données'),
        ('data/migrations/', '27 migrations SQL versionnées'), ('docs/evidence/RAPPORT.md', 'Rapport avant/après généré'),
        ('docs/evidence/matrice-conformite.md', 'Couverture de l\'énoncé ligne par ligne'),
        ('docs/evidence/GUIDE-SOUTENANCE.md', 'Déroulé de la démonstration et plan B'),
        ('docs/DOSSIER-SOUTENANCE.md', 'Synthèse et questions probables du jury'),
    ], widths=(6, 10.5))

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / 'Market-Hardware-Rapport.docx'
    doc.save(path)
    print(path)


if __name__ == '__main__':
    build()
