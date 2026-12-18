"""Builds the defence slides: docs/rapport/Market-Hardware-Soutenance.pptx (16:9, speaker notes in French).

Reuses the figures drawn by scripts/build-platform-report.py (run it first). Needs python-pptx, which is not a project
dependency. The PDF is exported by PowerPoint with scripts/export-report-pdf.ps1.
"""
import json
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Pt

ROOT = Path(__file__).resolve().parents[1]
FIG = ROOT / 'docs/rapport/figures'
EVIDENCE = ROOT / 'docs/evidence'
GREEN, INK, MUTED, LIGHT, WHITE = (RGBColor(0x20, 0x58, 0x3F), RGBColor(0x1F, 0x2A, 0x33), RGBColor(0x5B, 0x67, 0x70),
                                   RGBColor(0xEE, 0xF3, 0xF0), RGBColor(0xFF, 0xFF, 0xFF))
W, H = Emu(12192000), Emu(6858000)


def load(path):
    return json.loads((EVIDENCE / path).read_text(encoding='utf-8'))


class Deck:
    def __init__(self):
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = W, H
        self.blank = self.prs.slide_layouts[6]
        self.number = 0

    def text(self, slide, left, top, width, height, lines, size=18, color=INK, bold=False, align=PP_ALIGN.LEFT):
        box = slide.shapes.add_textbox(Emu(left), Emu(top), Emu(width), Emu(height))
        frame = box.text_frame
        frame.word_wrap = True
        for i, line in enumerate(lines if isinstance(lines, list) else [lines]):
            paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            paragraph.alignment = align
            bullet = isinstance(line, tuple)
            head, rest = (line if bullet else ('', line))
            if head:
                run = paragraph.add_run()
                run.text = head
                run.font.bold, run.font.size, run.font.color.rgb = True, Pt(size), GREEN
            run = paragraph.add_run()
            run.text = rest
            run.font.size, run.font.color.rgb, run.font.bold = Pt(size), color, bold
            paragraph.space_after = Pt(size * 0.45)
        return box

    def slide(self, title, notes, subtitle=None):
        self.number += 1
        slide = self.prs.slides.add_slide(self.blank)
        band = slide.shapes.add_shape(1, 0, 0, W, Emu(80000))
        band.fill.solid()
        band.fill.fore_color.rgb = GREEN
        band.line.fill.background()
        self.text(slide, 600000, 300000, 11000000, 700000, title, size=30, color=GREEN, bold=True)
        if subtitle:
            self.text(slide, 600000, 950000, 11000000, 450000, subtitle, size=15, color=MUTED)
        self.text(slide, 600000, 6400000, 11000000, 300000,
                  f'Market Hardware · soutenance du Bloc 1 · {self.number}', size=10, color=MUTED)
        slide.notes_slide.notes_text_frame.text = notes
        return slide

    def picture(self, slide, name, left, top, width):
        slide.shapes.add_picture(str(FIG / f'{name}.png'), Emu(left), Emu(top), width=Emu(width))

    def tiles(self, slide, items, top=1700000):
        width, gap = 2550000, 150000
        for i, (value, label) in enumerate(items):
            col, row = i % 4, i // 4
            left, y = 600000 + col * (width + gap), top + row * 1900000
            card = slide.shapes.add_shape(1, Emu(left), Emu(y), Emu(width), Emu(1700000))
            card.fill.solid()
            card.fill.fore_color.rgb = LIGHT
            card.line.fill.background()
            self.text(slide, left + 120000, y + 180000, width - 240000, 700000, value, size=30, color=GREEN, bold=True)
            self.text(slide, left + 120000, y + 900000, width - 240000, 750000, label, size=13, color=INK)

    def save(self, path):
        self.prs.save(path)


def build():
    invoices, mails = load('etape20-factures/run.json'), load('etape21-e-mails/run.json')
    proof = load('etape25-preuve-neo4j/run.json')
    d = Deck()

    # 1. Title
    d.number += 1
    s = d.prs.slides.add_slide(d.blank)
    bg = s.shapes.add_shape(1, 0, 0, W, H)
    bg.fill.solid()
    bg.fill.fore_color.rgb = GREEN
    bg.line.fill.background()
    d.text(s, 800000, 2000000, 10500000, 1000000, 'Market Hardware', size=54, color=WHITE, bold=True)
    d.text(s, 800000, 3000000, 10500000, 900000,
           'Une plateforme data de bout en bout pour un e-commerce de matériel informatique', size=24, color=WHITE)
    d.text(s, 800000, 4600000, 10500000, 900000, ['Projet final du Bloc 1 — Mastère Data & GenAI Engineering, EFREI',
                                                  'Équipe Market Hardware · 16/12/2026'], size=16, color=WHITE)
    s.notes_slide.notes_text_frame.text = ('Bonjour. Nous présentons Market Hardware : la plateforme data d\'un vendeur en '
        'ligne de matériel informatique, construite pour tenir le Black Friday. 25 minutes : le besoin, l\'architecture, '
        'les quatre volets, une démonstration en direct, puis vos questions.')

    s = d.slide('Le besoin de Market', 'Rappeler le sujet en une minute : chiffres à J+1, bases cloisonnées, pas de temps '
                'réel, et le Black Friday comme épreuve. Les quatre volets correspondent aux quatre modules du semestre.')
    d.text(s, 600000, 1500000, 5400000, 4500000, [
        ('Aujourd\'hui : ', 'chiffres à J+1, bases cloisonnées, aucune vision en direct.'),
        ('Objectif 1 : ', 'unifier stockage transactionnel et analytique.'),
        ('Objectif 2 : ', 'exposer les données par des API documentées.'),
        ('Objectif 3 : ', 'réagir en quasi temps réel (rupture, paiement, panier abandonné).'),
        ('Objectif 4 : ', 'tenir le Black Friday sans dégradation.')], size=18)
    d.text(s, 6400000, 1500000, 5200000, 4500000, [
        ('Volet 1 · ', 'Stockage SQL et NoSQL'), ('Volet 2 · ', 'Data lake et lakehouse'),
        ('Volet 3 · ', 'Plateforme et API'), ('Volet 4 · ', 'Temps réel'),
        ('Contrôle du jury : ', 'tout chiffre affiché vient des bases, des API ou de Kafka.')], size=18)

    s = d.slide('Notre réponse en chiffres', 'Insister : chaque chiffre est mesuré et rejouable par un script dans '
                'docs/evidence. Ce ne sont pas des estimations.')
    d.tiles(s, [('44', 'services démarrés en une commande'), ('× 266,9', 'chargement des factures'),
                ('98,1 %', 'de réussite en rafale Black Friday (24 % avant)'), ('0 / 226', 'commande perdue pendant 13 pannes provoquées'),
                (f"{invoices['steady']['payment_to_invoice_ready']['median_s']:.1f} s".replace('.', ','), 'du paiement à la facture PDF'),
                (f"{mails['steady']['payment_to_email_sent']['median_s']:.1f} s".replace('.', ','), 'du paiement à l\'e-mail'),
                ('0', 'compatibilité affirmée sans preuve Neo4j'), ('753', 'tests automatisés verts')])

    s = d.slide('Architecture', 'Quatre principes : chaque service possède ses données ; aucun événement perdu grâce à '
                'l\'outbox ; le PIM est la source de vérité du catalogue ; le stockage est séparé du calcul. '
                'Montrer le parcours d\'une commande de haut en bas.', '5 couches, 44 services, un démarrage en une commande')
    d.picture(s, 'architecture', 1300000, 1450000, 9500000)

    s = d.slide('Volet 1 · Stockage', 'Un moteur par usage : exactitude pour l\'argent et le stock (PostgreSQL, ACID), '
                'souplesse pour les fiches (MongoDB), graphe pour les compatibilités (Neo4j). Les triggers métier '
                'étaient quadratiques : mesuré, corrigé, × 266,9. Le partitionnement des commandes a été mesuré puis '
                'écarté : 12 fois plus lent à la recherche.', 'ADR 0007, 0011, 0018')
    d.text(s, 600000, 1600000, 11000000, 4600000, [
        ('PostgreSQL : ', '4 schémas métier, un rôle par service, règles en base avec un test négatif chacune.'),
        ('MongoDB : ', 'catalogue publié, fiches aux caractéristiques variables.'),
        ('Neo4j : ', '353 000 compatibilités validées, avec règle, version et provenance.'),
        ('Index mesurés : ', 'factures × 266,9, réservations × 4,8 (plans EXPLAIN avant/après).'),
        ('Partitionnement sur mesure : ', 'journaux techniques par jour ; commandes non (12 fois plus lent).'),
        ('Sauvegarde : ', 'scripts pour les 4 bases et MinIO, restauration testée sur cibles isolées.')], size=18)

    s = d.slide('Volet 2 · Lakehouse', 'Les quatre zones, le passage de l\'une à l\'autre, la pseudonymisation dès '
                'staging. Anecdote à raconter : le contrat de données a découvert que seuls 5,91 % du chiffre '
                'd\'affaires étaient classés. Le rejeu Kafka reconstruit des tables identiques.', 'ADR 0005, 0021 à 0023, 0025')
    d.picture(s, 'lakehouse', 600000, 1450000, 6400000)
    d.text(s, 7200000, 1500000, 4400000, 4700000, [
        ('Delta sur MinIO, ', 'Spark streaming et batch.'), ('Contrats de données : ', '5,91 % → 99,25 % du CA classé.'),
        ('Calcul à la demande : ', '0 Mo au repos ; DuckDB en 5 s.'), ('Rejeu Kafka : ', '68 279 événements, tables identiques.'),
        ('Reverse ETL : ', 'meilleures ventes en boutique en 32 s.')], size=16)

    s = d.slide('Volet 3 · Plateforme et API', 'REST et GraphQL avec contrats vérifiés à chaque commit, adresses '
                'versionnées /api/v1. Passerelle Traefik avec limite globale et limite par client. Résilience : '
                'délais, nouvelles tentatives, disjoncteur, Saga, idempotence. Au Black Friday, le site passait de '
                '24 % à 98,1 % de réussite en rafale.', 'ADR 0003, 0006, 0015')
    d.text(s, 600000, 1500000, 5200000, 4700000, [
        ('7 API : ', 'REST + GraphQL, contrats vérifiés en CI, /api/v1.'), ('Traefik : ', 'entrée unique, limites par client.'),
        ('Saga + outbox : ', 'pas de double débit, compensation.'), ('Observabilité : ', 'Prometheus, Grafana, Jaeger, alertes.')],
        size=17)
    d.picture(s, 'black-friday', 6000000, 1700000, 5700000)

    s = d.slide('Volet 4 · Temps réel', 'Quatre topics versionnés. Fenêtre de session de 30 minutes pour les paniers '
                'abandonnés, watermark de 10 minutes pour les pics. Checkpoint : reprise exacte après arrêt. '
                'Arbitrage à défendre : au moins une fois + dédoublonnage, prouvé par 10 rejeux = 1 facture, 1 e-mail.',
                'ADR 0017, 0026, 0027')
    d.text(s, 600000, 1600000, 11000000, 4600000, [
        ('Kafka : ', 'commandes, paiements, stock et colis, clics — topics versionnés v1.'),
        ('Spark Structured Streaming : ', 'session de 30 min (panier abandonné), watermark de 10 min (pics de commandes).'),
        ('Reprise : ', 'checkpoint par requête, reprise exacte après arrêt du worker.'),
        ('Garantie : ', 'au moins une fois + dédoublonnage par event_id : 10 rejeux = 1 facture, 1 e-mail.'),
        ('Événements métier : ', 'facture PDF en 2,4 s, e-mail en 4,8 s, sans perte si un worker tombe.'),
        ('Streaming 34 s → 0,25 s : ', 'règles par lot et compactage des petits fichiers.')], size=18)

    s = d.slide('Pannes provoquées', 'Treize composants arrêtés tour à tour pendant 60 s avec des achats en continu : '
                'seuls Traefik, le catalogue et le stock bloquent l\'achat. Kafka peut tomber : les événements attendent '
                'dans l\'outbox. Et cette campagne a révélé une API analytique tuée en boucle, corrigée.', 'ADR 0024')
    d.picture(s, 'spof', 1700000, 1400000, 8700000)

    s = d.slide('Sécurité et rôles', 'JWT de 15 minutes, mots de passe Argon2, 401 et 403 journalisés. Trois rôles '
                'pour les personnes plus les comptes techniques avec liste d\'appelants. Arbitrage : le catalogue est géré '
                'dans UnoPim avec ses propres rôles ; découper staff en analyst et logistics ne change pas le mécanisme.',
                'Authentification, autorisation, moindre droit')
    d.text(s, 600000, 1600000, 11000000, 4600000, [
        ('Authentification : ', 'JWT signé de 15 min, Argon2, renouvellement par cookie protégé.'),
        ('Autorisation : ', 'client, personnel, administrateur + comptes techniques (liste d\'appelants par route).'),
        ('Refus tracés : ', '401 (non identifié) et 403 (interdit) écrits dans les journaux.'),
        ('Moindre droit : ', 'un rôle PostgreSQL par service, Neo4j en lecture seule, bucket de factures privé.'),
        ('Limites : ', '100 requêtes/s globales, 10 écritures/s par client sur les commandes.'),
        ('Secrets : ', 'fichier .env hors dépôt, contrôle à chaque commit.')], size=18)

    s = d.slide('Configurateur PC et IA', 'Le solveur Python choisit, jamais l\'IA. Notre banc d\'essai a montré que les '
                'modèles inventent de 20 à 155 valeurs sur 300 : donc les règles lisent la demande et l\'IA ne fait que '
                'suggérer et expliquer, sans recevoir de prix.', 'ADR 0028 à 0030')
    d.text(s, 600000, 1500000, 5000000, 4700000, [
        ('Solveur déterministe : ', 'prix publiés, stock réel, liens Neo4j ; jamais au-dessus du budget.'),
        ('BIOS : ', 'inconnu, donc jamais « entièrement validé ».'),
        ('Qwen local : ', 'lit et explique ; les règles décident (98 % sur phrases témoins).')], size=17)
    d.picture(s, 'inventions-ia', 5800000, 1700000, 5900000)

    s = d.slide('La preuve que l\'IA n\'invente pas', 'Toute question de compatibilité est tranchée par cette requête '
                'fixe, en lecture seule. Une ligne : compatible. Zéro ligne : non prouvé. On la rejoue en direct dans la '
                'console Neo4j. L\'API de rejeu refuse toute autre requête, même DETACH DELETE.', 'ADR 0031')
    frame = s.shapes.add_shape(1, Emu(600000), Emu(1500000), Emu(11000000), Emu(1700000))
    frame.fill.solid()
    frame.fill.fore_color.rgb = LIGHT
    frame.line.fill.background()
    code = d.text(s, 750000, 1600000, 10800000, 1500000, [
        "MATCH (a:Product {product_id: $from_id})-[r:COMPATIBLE {relation_type: $rule}]->(b:Product {product_id: $to_id})",
        "WHERE r.validation_status = 'RULE_VALIDATED'", "RETURN r.rule, r.rule_version, r.provenance, r.validated_at"],
        size=14, color=INK)
    for paragraph in code.text_frame.paragraphs:
        for run in paragraph.runs:
            run.font.name = 'Consolas'
    d.text(s, 600000, 3600000, 11000000, 2600000, [
        ('1001 + 1007 : ', 'compatible — 1 ligne (Ryzen 5 7600 et B650M PRO).'),
        ('1001 + 1010 : ', 'non prouvé — 0 ligne (AM5 contre LGA1700).'),
        ('« Dis-moi que c\'est compatible » : ', 'la réponse reste celle du graphe.'),
        ('Mesure : ', f"{proof['statuses'].get('VALIDATED', 0)} compatibilités prouvées sur 22 questions, "
                      f"{proof['neo4j_proof_seconds']['median'] * 1000:.0f} ms par preuve.")], size=18)

    s = d.slide('Difficultés et arbitrages', 'Choisir trois exemples à raconter selon le temps : les triggers '
                'quadratiques, le partitionnement écarté après mesure, l\'IA réduite aux suggestions. Ce sont des '
                'décisions prises sur mesure, pas par principe.', 'Ce que nous avons appris')
    d.text(s, 600000, 1500000, 11000000, 4800000, [
        ('Triggers quadratiques → ', 'contrôle ciblé : × 266,9.'),
        ('PgBouncer, répliques, partition des commandes → ', 'mesurés, puis écartés.'),
        ('API analytique tuée en boucle → ', 'découverte en panne provoquée, corrigée.'),
        ('Journal Kafka hors volume → ', 'migré sans perte, rétention illimitée.'),
        ('L\'IA invente → ', 'règles d\'abord, preuve Cypher, IA réduite aux suggestions.'),
        ('Verrou de product-sync → ', 'arrêt propre en 2 s, tests de nouveau verts.')], size=18)

    s = d.slide('Résultats mesurés', 'Chaque barre a son script et son fichier JSON. Le rapport avant/après est généré '
                'automatiquement à partir de ces mesures.', 'Avant / après, chaque mesure rejouable')
    d.picture(s, 'gains', 1300000, 1450000, 9600000)

    s = d.slide('Démonstration', 'Suivre le guide : docs/evidence/GUIDE-SOUTENANCE.md. Plan B : demo-jury.ps1 -Auto '
                'déroule tout en 40 s. Pour l\'assistant, arrêter Ollama si une réponse dépasse 30 s.', 'Environ 20 minutes en direct')
    d.text(s, 600000, 1500000, 11000000, 4800000, [
        ('1 · ', 'Commande avec code promo, colis suivi jusqu\'à « livré », facture PDF, e-mail.'),
        ('2 · ', 'Alerte de livraison en retard, panier abandonné dans l\'admin.'),
        ('3 · ', 'Lakehouse : clics en direct, DuckDB, contrats, rejeu refusé vers la production.'),
        ('4 · ', 'Kafka arrêté pendant des commandes, puis reprise ; 401 et 403.'),
        ('5 · ', 'Configurateur PC et preuve Cypher rejouée dans la console Neo4j.')], size=19)

    s = d.slide('Limites et perspectives', 'Dire franchement les limites : c\'est ce que le jury attend. Puis les '
                'perspectives.', None)
    d.text(s, 600000, 1500000, 5300000, 4800000, [
        ('Limites', ''), ('· ', 'Mesures sur une seule machine.'), ('· ', 'Paiements et transporteur simulés.'),
        ('· ', 'CI distante non vérifiée.'), ('· ', 'Trois rôles applicatifs.'), ('· ', 'IA lente sur processeur.')], size=18)
    d.text(s, 6300000, 1500000, 5300000, 4800000, [
        ('Perspectives', ''), ('· ', 'Répliques de Traefik, catalogue et stock.'), ('· ', 'Déploiement Kubernetes.'),
        ('· ', 'Carte graphique pour l\'IA.'), ('· ', 'Rôles analyst et logistics.')], size=18)

    d.number += 1
    s = d.prs.slides.add_slide(d.blank)
    bg = s.shapes.add_shape(1, 0, 0, W, H)
    bg.fill.solid()
    bg.fill.fore_color.rgb = GREEN
    bg.line.fill.background()
    d.text(s, 800000, 2600000, 10500000, 1000000, 'Merci — vos questions', size=48, color=WHITE, bold=True,
           align=PP_ALIGN.CENTER)
    d.text(s, 800000, 3800000, 10500000, 800000, 'Dossier technique, ADR et preuves : dépôt GitHub, branche main',
           size=18, color=WHITE, align=PP_ALIGN.CENTER)
    s.notes_slide.notes_text_frame.text = 'Réponses prêtes : docs/DOSSIER-SOUTENANCE.md, partie « Questions probables ».'

    out = ROOT / 'docs/rapport/Market-Hardware-Soutenance.pptx'
    d.save(out)
    print(out, d.number, 'diapositives')


if __name__ == '__main__':
    build()
