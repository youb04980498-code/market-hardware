"""Conversational PC assistant (step 22b, ADR 0029): the LLM interprets and explains; the solver decides.

1. Constraints are extracted by Qwen (structured JSON) or, when the LLM is unavailable, by rules. Every number
   the LLM returns must appear in the user's message (grounding); an ungrounded number is dropped, never used.
2. Without a budget, the assistant asks for one: it never invents it.
3. The deterministic solver (builds.build) composes the PC: parts, prices, stock and compatibility.
4. The reply's figures (total, remaining budget, parts) come from a deterministic summary of the solver's result.
   Qwen only adds 2-3 sentences on why the processor and graphics card suit the usage, from those parts' names and
   scores; a sentence quoting a price or a frame rate is rejected and the summary is used alone.
"""
import json
import re
import unicodedata

from ..clients import llm
from ..schemas.build import BuildRequest, Preferences, Requirements
from . import builds

FIELDS = ('budget_euros', 'usage', 'min_ram_gb', 'min_storage_gb', 'cpu_brand')
SCHEMA = {'type': 'object', 'required': list(FIELDS), 'properties': {
    'budget_euros': {'type': ['number', 'null']},
    'usage': {'type': ['string', 'null'], 'enum': ['gaming', 'creation', 'office', None]},
    'min_ram_gb': {'type': ['integer', 'null']}, 'min_storage_gb': {'type': ['integer', 'null']},
    'cpu_brand': {'type': ['string', 'null'], 'enum': ['AMD', 'Intel', None]}}}
EXTRACT = ("Tu extrais les contraintes d'une demande de configuration PC. Réponds uniquement en JSON. "
           "budget_euros : le budget en euros s'il est écrit, sinon null. usage : gaming (jeu), creation (montage, 3D, "
           "streaming), office (bureautique), sinon null. min_ram_gb : la mémoire demandée en Go, sinon null. "
           "min_storage_gb : le stockage demandé en Go (1 To = 1000), sinon null. cpu_brand : AMD ou Intel si demandé, "
           "sinon null. N'invente rien.")
EXPLAIN = ("Tu es vendeur dans une boutique de matériel informatique. En 2 ou 3 phrases courtes et en français, explique "
           "à un client pourquoi le processeur et la carte graphique ci-dessous conviennent à son usage. N'écris aucun prix, "
           "aucun montant, aucun nombre d'images par seconde, et ne cite aucune autre pièce que celles données.")
USAGE_LABEL = {'gaming': 'jeu vidéo', 'creation': 'création (montage vidéo, 3D)', 'office': 'bureautique'}
FORBIDDEN = re.compile(r'€|\beuros?\b|\bfps\b|images par seconde|\bprix\b|\bco[uû]te', re.IGNORECASE)
USAGE_WORDS = {'gaming': ('jeu', 'jouer', 'gaming', 'gamer', '1440p', '4k', 'fps'),
               'creation': ('montage', 'video', '3d', 'stream', 'creation', 'rendu', 'photo'),
               'office': ('bureau', 'bureautique', 'office', 'internet', 'mail', 'parents')}


def plain(text):
    return unicodedata.normalize('NFKD', text.lower()).encode('ascii', 'ignore').decode()


def numbers(message):
    """Every integer written in the message, with thousands separators removed (1 200, 1.200, 1 200)."""
    found = re.findall(r'\d(?:[\d   .]*\d)?', message)
    values = set()
    for raw in found:
        digits = re.sub(r'[   .]', '', raw)
        if digits.isdigit():
            values.add(int(digits))
    for small in re.findall(r'(\d+(?:[.,]\d+)?)\s*k\b', message.lower()):
        values.add(round(float(small.replace(',', '.')) * 1000))
    return values


def grounded(constraints, message):
    """Drops any number or brand the message does not contain (the LLM must not invent a budget, a capacity
    or a preference)."""
    written = numbers(message)
    result = dict(constraints)
    if result.get('budget_euros') is not None and round(result['budget_euros']) not in written:
        result['budget_euros'] = None
    if result.get('min_ram_gb') is not None and result['min_ram_gb'] not in written:
        result['min_ram_gb'] = None
    storage = result.get('min_storage_gb')
    if storage is not None and storage not in written and not (storage % 1000 == 0 and storage // 1000 in written):
        result['min_storage_gb'] = None
    brands = {'AMD': ('amd', 'ryzen'), 'Intel': ('intel', 'core')}
    if result.get('cpu_brand') and not any(re.search(r'(?<![a-z])' + word + r'(?![a-z])', plain(message))
                                           for word in brands.get(result['cpu_brand'], ())):
        result['cpu_brand'] = None  # a brand the customer did not name is a preference the LLM invented
    return result


def rules(message):
    """Rule-based extraction, used when the LLM is unavailable."""
    text = plain(message)
    budget = re.search(r'(\d[\d .  ]*)\s*(?:€|e\b|eur|euros?)', message.lower()) or \
        re.search(r'budget\D{0,12}(\d[\d .]*)', text)
    ram = re.search(r'(\d+)\s*(?:go|gb)\s*(?:de\s*)?(?:ram|memoire)', text)
    storage_to = re.search(r'(\d+)\s*(?:to|tb)\b', text)
    storage_go = re.search(r'(\d+)\s*(?:go|gb)\s*(?:de\s*)?(?:stockage|ssd|disque)', text)
    usage = next((u for u, words in USAGE_WORDS.items() if any(w in text for w in words)), None)
    brand = 'AMD' if re.search(r'\b(amd|ryzen)\b', text) else 'Intel' if re.search(r'\b(intel|core)\b', text) else None
    as_int = lambda m: int(re.sub(r'\D', '', m.group(1))) if m else None
    return {'budget_euros': as_int(budget), 'usage': usage, 'min_ram_gb': as_int(ram),
            'min_storage_gb': as_int(storage_to) * 1000 if storage_to else as_int(storage_go), 'cpu_brand': brand}


def extract(message):
    """(constraints, source, seconds): what the rules read for sure wins; the LLM only fills the gaps.

    Measured on 7 requests (docs/evidence/etape22-pc-builder/assistant.json), the LLM alone misread one usage
    ('streamer et faire de la 3D' as office) that the keywords read right; the LLM still reads the phrasings the
    rules miss. Every value, from either side, must be grounded in the message."""
    sure = grounded(rules(message), message)
    try:
        text, seconds = llm.chat(EXTRACT, message, schema=SCHEMA, max_tokens=120)
        raw = json.loads(text)
        guessed = grounded({key: raw.get(key) for key in FIELDS}, message)
    except (llm.LlmUnavailable, ValueError, AttributeError):
        return sure, 'rules', 0.0
    return {key: sure[key] if sure[key] is not None else guessed[key] for key in FIELDS}, 'llm', seconds


def valid(constraints):
    """Keeps only well-typed values (the previous turn's context comes back from the browser)."""
    checks = {'budget_euros': lambda v: isinstance(v, int | float) and not isinstance(v, bool),
              'usage': lambda v: v in ('gaming', 'creation', 'office'),
              'min_ram_gb': lambda v: isinstance(v, int) and not isinstance(v, bool) and 4 <= v <= 256,
              'min_storage_gb': lambda v: isinstance(v, int) and not isinstance(v, bool) and 64 <= v <= 16000,
              'cpu_brand': lambda v: v in ('AMD', 'Intel')}
    return {key: value if value is not None and checks[key](value) else None
            for key, value in ((k, (constraints or {}).get(k)) for k in FIELDS)}


def merge(previous, current):
    """A follow-up message only changes what it mentions ('et avec 32 Go ?')."""
    merged = valid(previous)
    merged.update({key: value for key, value in valid(current).items() if value is not None})
    return merged


def request_for(constraints):
    return BuildRequest(budget_cents=round(constraints['budget_euros'] * 100),
                        usage=constraints.get('usage') or 'gaming',
                        requirements=Requirements(min_ram_gb=constraints.get('min_ram_gb'),
                                                  min_storage_gb=constraints.get('min_storage_gb')),
                        preferences=Preferences(cpu_brand=constraints.get('cpu_brand')))


def facts(build):
    """Only what the explanation needs: the usage, the two performance parts and the memory. No amount."""
    items = {i['category']: i for i in build['items']}
    score = lambda i: i['justification'].split('Score ')[1].split(',')[0].split('.')[0] if 'Score ' in i['justification'] else ''
    gpu = items.get('GPU')
    return {'usage': USAGE_LABEL.get(build['usage'], build['usage']),
            'processeur': f"{items['CPU']['name']} (score {score(items['CPU'])})",
            'carte_graphique': f"{gpu['name']} (score {score(gpu)})" if gpu else 'puce graphique intégrée au processeur',
            'memoire': items['RAM']['name'] if 'RAM' in items else ''}


def template(build):
    if build['status'] != 'BUILD':
        return ('Aucune configuration complète, compatible et en stock ne tient dans ce budget. '
                + ' '.join(build['adjustments']))
    items = {i['category']: i['name'] for i in build['items']}
    gpu = f" et la carte graphique {items['GPU']}" if 'GPU' in items else ' avec la puce graphique intégrée'
    return (f"Voici une configuration à {builds.money(build['total_cents'])}, qui laisse "
            f"{builds.money(build['remaining_cents'])} sur votre budget. Elle associe le processeur {items['CPU']}{gpu}, "
            f"qui donnent le meilleur score possible pour cet usage dans le budget. Toutes les pièces partent de "
            f"l'entrepôt {build['warehouse']}. Chaque compatibilité est prouvée par le graphe, sauf la version du BIOS, "
            "que les fiches ne précisent pas : la configuration n'est donc pas déclarée entièrement validée.")


def explain(build):
    """(text, source, seconds). Every figure comes from the deterministic summary; the LLM only adds 2-3 sentences
    on why the processor and graphics card suit the usage, rejected if they mention any price or frame rate."""
    summary = template(build)
    if build['status'] != 'BUILD':
        return summary, 'template', 0.0
    try:
        text, seconds = llm.chat(EXPLAIN, json.dumps(facts(build), ensure_ascii=False), max_tokens=110)
    except llm.LlmUnavailable:
        return summary, 'template', 0.0
    text = ' '.join(text.split())
    if not text or FORBIDDEN.search(text):
        return summary, 'template', seconds
    return f'{text}\n\n{summary}', 'llm', seconds


def chat(body):
    constraints, source, extract_s = extract(body.message)
    constraints = merge(body.context, constraints)
    result = {'constraints': constraints, 'constraints_source': source, 'model': llm.model(), 'build': None,
              'explanation_source': None, 'llm_seconds': {'extract': round(extract_s, 2), 'explain': 0.0}}
    if constraints.get('budget_euros') is None:
        result.update(status='needs_information', reply='Quel est votre budget, en euros ? '
                      'Précisez aussi l\'usage (jeu, création ou bureautique) si vous le souhaitez.')
        return result
    if not 100 <= constraints['budget_euros'] <= 20_000:
        result.update(status='needs_information', reply='Le configurateur accepte un budget de 100 à 20 000 €.')
        return result
    build = builds.build(request_for(constraints))
    reply, explanation_source, explain_s = explain(build)
    result['llm_seconds']['explain'] = round(explain_s, 2)
    result.update(status=build['status'], reply=reply, build=build, explanation_source=explanation_source)
    return result
