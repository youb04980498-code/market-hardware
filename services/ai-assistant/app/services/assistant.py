"""Conversational PC assistant (step 22b, ADR 0029): the LLM interprets and explains; the solver decides.

1. The rules decide what the request says (step 23, ADR 0030: they beat every LLM tested on 80 annotated
   sentences). Qwen's reading (structured JSON) only produces suggestions the customer must confirm; every
   number and brand it returns must appear in the message (grounding), otherwise it is dropped.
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
from . import builds, compatibility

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
# Step 23: keywords extended from the 60-sentence bench (games and software named without the word "jeu").
USAGE_WORDS = {
    'gaming': ('jeu', 'jeux', 'jouer', 'joue', 'gaming', 'gamer', '1440p', '4k', 'fps', 'fortnite', 'valorant',
               'minecraft', 'cyberpunk', 'gta', 'warzone', 'call of duty', 'elden ring', 'league of legends', 'cs2'),
    'creation': ('montage', 'video', '3d', 'stream', 'streamer', 'creation', 'rendu', 'photo', 'blender', 'davinci',
                 'resolve', 'premiere', 'after effects', 'photoshop', 'lightroom', 'obs'),
    'office': ('bureau', 'bureautique', 'office', 'internet', 'mail', 'mails', 'parents', 'excel', 'word', 'bosser',
               'teletravail', 'travail', 'etudes'),
}
NUMBER_WORDS = {'zero': 0, 'un': 1, 'une': 1, 'deux': 2, 'trois': 3, 'quatre': 4, 'cinq': 5, 'six': 6, 'sept': 7,
                'huit': 8, 'neuf': 9, 'dix': 10, 'onze': 11, 'douze': 12, 'treize': 13, 'quatorze': 14, 'quinze': 15,
                'seize': 16, 'vingt': 20, 'vingts': 20, 'trente': 30, 'quarante': 40, 'cinquante': 50,
                'soixante': 60, 'cent': 100, 'cents': 100, 'mille': 1000}
CURRENCY = r'(?:€|e\b|eur\b|euros?\b|balles\b|boules\b)'
RAM_SIZES = {4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256}
BRAND_WORDS = {'AMD': r'(?:amd|ryzen|threadripper)', 'Intel': r'(?:intel|core\s+(?:i[3579]|ultra)|i[3579](?:-\d+)?)'}


def plain(text):
    return unicodedata.normalize('NFKD', text.lower()).encode('ascii', 'ignore').decode()


def words_value(words):
    """French number words to an integer ('deux mille cinq cents' -> 2500, 'quatre-vingt' -> 80)."""
    total = current = 0
    for word in words:
        value = NUMBER_WORDS[word]
        if value == 1000:
            total, current = total + (current or 1) * 1000, 0
        elif value == 100:
            current = (current or 1) * 100
        elif value == 20 and current % 100 == 4:
            current += 76
        else:
            current += value
    return total + current


def word_numbers(text):
    """(value, end position) of every run of French number words in a plain-ASCII text."""
    found = []
    alternatives = '|'.join(sorted(NUMBER_WORDS, key=len, reverse=True))
    for run in re.finditer(r'\b(?:' + alternatives + r')\b(?:[\s-]+(?:et[\s-]+)?(?:' + alternatives + r')\b)*', text):
        words = [w for w in re.split(r'[\s-]+', run.group(0)) if w in NUMBER_WORDS]
        if words not in (['un'], ['une']):
            found.append((words_value(words), run.end()))
    return found


def numbers(message):
    """Every integer written in the message: digits with thousands separators removed (1 200, 1.200), '1,2k' and
    amounts in words ('deux mille euros')."""
    values = set()
    for raw in re.findall(r'\d(?:[\d   .]*\d)?', message):
        digits = re.sub(r'[   .]', '', raw)
        if digits.isdigit():
            values.add(int(digits))
    for small in re.findall(r'(\d+(?:[.,]\d+)?)\s*k\b', message.lower()):
        values.add(round(float(small.replace(',', '.')) * 1000))
    values.update(value for value, _ in word_numbers(plain(message)))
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
    brand = result.get('cpu_brand')
    if brand in BRAND_WORDS and not any(re.search(r'\b' + words + r'\b', plain(message)) for words in BRAND_WORDS.values()):
        result['cpu_brand'] = None  # no brand named at all: a preference the LLM invented
    return result


def budget_of(message, text):
    """The budget in euros: digits or words followed by a currency, '1,2k', then 'budget ... N'."""
    digits = re.search(r'(\d[\d   .]*)\s*' + CURRENCY, message.lower())
    if digits:
        return int(re.sub(r'\D', '', digits.group(1)))
    thousands = re.search(r'(\d+(?:[.,]\d+)?)\s*k\b', text)
    if thousands:
        return round(float(thousands.group(1).replace(',', '.')) * 1000)
    for value, end in word_numbers(text):
        if re.match(r'\s*' + CURRENCY, text[end:]):
            return value
    labelled = re.search(r'budget\D{0,12}(\d[\d .]*)', text)
    return int(re.sub(r'\D', '', labelled.group(1))) if labelled else None


def usage_of(text):
    """The main usage: the one after 'surtout' when several are named, else the first one named.
    'jeu video' is gaming, not video editing; 'je ne joue pas' removes gaming."""
    text = re.sub(r'\bjeux?\s+videos?\b', 'jeu', text)
    found = {}
    for usage, words in USAGE_WORDS.items():
        positions = [m.start() for w in words for m in re.finditer(r'\b' + re.escape(w) + r'\b', text)]
        if positions:
            found[usage] = min(positions)
    if re.search(r'\b(?:ne\s+joue\s+(?:pas|jamais)|pas\s+pour\s+jouer|sans\s+jeux?)\b', text):
        found.pop('gaming', None)
    main = re.search(r'\b(?:surtout|principalement|avant tout|essentiellement)\b', text)
    if main and found:
        after = {u: p for u, p in found.items() if p > main.start()}
        if after:
            return min(after, key=after.get)
    return min(found, key=found.get) if found else None


def brand_of(text):
    """AMD or Intel, from names (Ryzen, i5, Core Ultra) and refusals ('pas d'Intel' means AMD)."""
    refusal = r"\b(?:pas|sans|jamais|ni|ne\s+veux\s+pas)\s+(?:d'|de\s+|d\s+)?"
    for brand, other in (('Intel', 'AMD'), ('AMD', 'Intel')):
        if re.search(refusal + BRAND_WORDS[brand] + r'\b', text):
            return other
    for brand in ('AMD', 'Intel'):
        if re.search(r'\b' + BRAND_WORDS[brand] + r'\b', text):
            return brand
    return None


def ram_of(text):
    labelled = re.search(r'(\d+)\s*(?:go|gb)\s*(?:de\s*)?(?:ram|memoire)', text)
    if labelled:
        return int(labelled.group(1))
    # A memory size with no storage word right after it ('64 Go ce serait bien') is RAM.
    for match in re.finditer(r'(\d+)\s*(?:go|gb)\b(?!\s*(?:de\s*)?(?:ssd|stockage|disque|nvme|hdd))', text):
        if int(match.group(1)) in RAM_SIZES:
            return int(match.group(1))
    return None


def rules(message):
    """Rule-based extraction: what is read for sure, and the whole reading when the LLM is unavailable."""
    text = plain(message)
    storage_to = re.search(r'(\d+)\s*(?:to|tb)\b', text)
    storage_go = re.search(r'(\d+)\s*(?:go|gb)\s*(?:de\s*)?(?:stockage|ssd|disque|nvme|hdd)', text)
    storage = int(storage_to.group(1)) * 1000 if storage_to else int(storage_go.group(1)) if storage_go else None
    return {'budget_euros': budget_of(message, text), 'usage': usage_of(text), 'min_ram_gb': ram_of(text),
            'min_storage_gb': storage, 'cpu_brand': brand_of(text)}


def extract(message):
    """(constraints, suggestions, seconds): the rules decide what was asked; the LLM only suggests.

    Step 23 (ADR 0030), measured on 60 annotated sentences and 20 control sentences: the rules alone read 100 % and
    98 % of the fields; adding the LLM's guesses lowered that and added inventions (mostly a usage guessed for a
    sentence that names none). So a value only the LLM read is returned as a suggestion for the customer to
    confirm, never applied. Suggestions are grounded too: numbers and brands must be written in the message."""
    sure = grounded(rules(message), message)
    try:
        text, seconds = llm.chat(EXTRACT, message, schema=SCHEMA, max_tokens=120)
        raw = json.loads(text)
        guessed = valid(grounded({key: raw.get(key) for key in FIELDS}, message))
    except (llm.LlmUnavailable, ValueError, AttributeError):
        return sure, {}, None
    suggestions = {key: value for key, value in guessed.items() if value is not None and sure[key] is None}
    return sure, suggestions, seconds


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


SUGGESTION_LABEL = {'budget_euros': lambda v: f'un budget de {v:g} €', 'usage': lambda v: f'un usage {USAGE_LABEL[v]}',
                    'min_ram_gb': lambda v: f'{v} Go de mémoire', 'min_storage_gb': lambda v: f'{v} Go de stockage',
                    'cpu_brand': lambda v: f'un processeur {v}'}


def suggestion_text(suggestions):
    if not suggestions:
        return ''
    asked = ', '.join(SUGGESTION_LABEL[key](value) for key, value in suggestions.items())
    return f"\n\nJe ne l'ai pas lu dans votre message, mais vouliez-vous {asked} ? Confirmez-le pour que j'en tienne compte."


def chat(body):
    pair = compatibility.asked_pair(body.message)
    if pair:  # step 25: a compatibility question is answered by the graph, never by the LLM
        answer = compatibility.check(*pair)
        return {'status': 'COMPATIBILITY', 'reply': answer['answer'], 'compatibility': answer,
                'constraints': valid(body.context), 'constraints_source': 'rules', 'suggestions': {},
                'suggestions_source': None, 'explanation_source': None, 'model': llm.model(), 'build': None,
                'llm_seconds': {'extract': 0.0, 'explain': 0.0}}
    constraints, suggestions, extract_s = extract(body.message)
    constraints = merge(body.context, constraints)
    suggestions = {key: value for key, value in suggestions.items() if constraints.get(key) is None}
    result = {'constraints': constraints, 'constraints_source': 'rules', 'suggestions': suggestions,
              'suggestions_source': 'llm' if extract_s is not None else None, 'model': llm.model(), 'build': None,
              'explanation_source': None, 'llm_seconds': {'extract': round(extract_s or 0.0, 2), 'explain': 0.0}}
    if constraints.get('budget_euros') is None:
        result.update(status='needs_information', reply='Quel est votre budget, en euros ? '
                      'Précisez aussi l\'usage (jeu, création ou bureautique) si vous le souhaitez.'
                      + suggestion_text(suggestions))
        return result
    if not 100 <= constraints['budget_euros'] <= 20_000:
        result.update(status='needs_information', reply='Le configurateur accepte un budget de 100 à 20 000 €.')
        return result
    build = builds.build(request_for(constraints))
    reply, explanation_source, explain_s = explain(build)
    result['llm_seconds']['explain'] = round(explain_s, 2)
    result.update(status=build['status'], reply=reply + suggestion_text(suggestions), build=build,
                  explanation_source=explanation_source)
    return result
