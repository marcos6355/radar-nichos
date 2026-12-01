"""Clasificación local por nichos (sin IA), keywords de títulos y bloqueo de campos editados a mano."""
import json
import re
import unicodedata
from collections import Counter

EDITABLE = ("niche", "subniche", "is_faceless", "content_style", "estimated_rpm_tier")

# nicho: (inicios de palabra en inglés y español, temas de topicDetails)
NICHES = {
    "Historia": (r"history|historia|ancient|antigu|empire|imperio|ww2|world war|guerra mundial|medieval|romans?\b|roman empire|imperio romano|egypt|"
                 r"civiliz|battle|batalla|dinast", ()),
    "Mitología y religión": (r"myth|mitolog|bible|biblia|jesus|greek gods|norse|angel\b|prophec|profec", ("Religion",)),
    "True crime": (r"true crime|crimen|murder|asesin|killer|detective|police case|caso real|heist|robo\b", ()),
    "Misterio y conspiración": (r"myster|misterio|unsolved|sin resolver|conspira|paranormal|ufo\b|ovni|creepy", ()),
    "Terror y relatos": (r"horror|terror|scary|miedo|creepypasta|haunted|relatos", ()),
    "Historias narradas": (r"reddit|aita\b|revenge|venganza|story time|storytime|stories|historias|bedtime|cuentos", ()),
    "Infantil": (r"kids\b|niños|nursery|rhymes|toddler|baby\b|cartoon|dibujos animados", ()),
    "Animación": (r"animation|animated|animaci[oó]n|animado|anime\b|manga\b|toons", ()),
    "Ciencia y espacio": (r"science|ciencia|space\b|espacio|universe|universo|planet|physics|f[ií]sica|nasa|galax", ()),
    "Geografía y países": (r"geograph|geograf|countries|pa[ií]ses|country comparison|mapas?\b|maps?\b", ()),
    "Finanzas y negocios": (r"financ|finanzas|money|dinero|invest|invert|stocks?\b|bolsa|crypto|cripto|business|negocio|"
                            r"econom|millionaire|millonario|passive income", ("Business",)),
    "Tecnología e IA": (r"tech|tecnolog|artificial intelligence|inteligencia artificial|chatgpt|iphone|gadget|software|"
                        r"ai news", ("Technology",)),
    "Psicología y desarrollo": (r"psycholog|psicolog|stoic|estoic|motivat|motivaci[oó]n|self improvement|mindset|"
                                r"disciplin|h[aá]bitos", ()),
    "Salud y fitness": (r"health|salud|fitness|workout|diet\b|dieta|nutrition|nutrici[oó]n|yoga|ejercicio",
                        ("Health", "Physical fitness")),
    "Relajación y sueño": (r"sleep|dormir|relax|meditat|meditaci[oó]n|lofi|lo-fi|rain sounds|lluvia|asmr|ambience", ()),
    "Películas y series": (r"movie|pel[ií]cula|recap\b|film|tv series|cinema", ("Film", "Television program")),
    "Videojuegos": (r"gameplay|gaming|minecraft|roblox|walkthrough|videojuego|gta\b|fortnite",
                    ("Video game culture", "Action game", "Role-playing video game")),
    "Música": (r"music video|official video|canci[oó]n|playlist|remix", ("Music",)),
    "Naturaleza y animales": (r"animals?\b|animales|nature\b|naturaleza|wildlife|fauna|ocean|oc[eé]ano|mascotas",
                              ("Pet", "Animal")),
    "Desastres y supervivencia": (r"disaster|desastre|survival|superviv|plane crash|shipwreck|naufragio", ()),
    "Motor": (r"cars?\b|coches|truck|cami[oó]n|motorcycle|motos?\b", ("Vehicle",)),
    "Viajes": (r"travel|viajes?\b|turismo|walking tour", ("Tourism",)),
    "Cocina": (r"cooking|cocina|recipe|receta|food\b|comida|mukbang", ("Food",)),
    "Curiosidades y rankings": (r"top 10|facts\b|curiosidades|datos curiosos|what if|qu[eé] pasar[ií]a|did you know|"
                                r"sab[ií]as", ()),
}
_PATTERNS = {name: re.compile(r"\b(?:" + words + ")", re.I) for name, (words, _) in NICHES.items()}
_GENERIC_TOPICS = ("Entertainment", "Lifestyle (sociology)", "Society", "Knowledge")

STOPWORDS = set("""a about after all also an and are as at be because been before best but by can could did do does
for from full get got had has have he her here his how if in into is it its just like made make me more most my new
no not of off on one only or other our out over part really she so some than that the their them then there these
they this those to too up us very video videos was we were what when where which who why will with would you your
episode ep official channel subscribe watch compilation vs de la el en y que los las un una unos unas por para con
sin del al se su sus lo le es son fue como cómo más pero qué este esta estos estas ese esa mi tu yo él ella nos ya
muy todo toda todos cuando donde porque capítulo parte completo
não ela ele uma com dos das pra para isso esse essa seu sua mais como mas foi ser vai você quando porque
der die das den dem ein eine einen und ist vor mit von auf nicht sich auch wie bei
les des une est dans pour pas sur avec qui que cette son ses
il lo gli che per non sono nel della""".split())


def _words(title):
    return re.findall(r"[^\W\d_]{3,}", unicodedata.normalize("NFC", title.lower()))


def title_keywords(titles, top=12):
    """Frases de 2 palabras repetidas y palabras frecuentes (modo manual de 'Buscar similares')."""
    singles, pairs = Counter(), Counter()
    for t in titles:
        w = _words(t)
        singles.update({x for x in w if x not in STOPWORDS})
        pairs.update({f"{a} {b}" for a, b in zip(w, w[1:]) if a not in STOPWORDS and b not in STOPWORDS})
    phrases = [p for p, n in pairs.most_common(top) if n >= 2][:top * 2 // 3]
    used = {w for p in phrases for w in p.split()}
    words = [w for w, _ in singles.most_common(top * 2) if w not in used]
    return (phrases + words)[:top]


def base_niche(seed, topics, description, titles):
    """Combina la keyword semilla (peso 3), los temas de YouTube (2) y las reglas de palabras (1 por texto)."""
    score = Counter()
    texts = [description or ""] + list(titles)
    for name, pattern in _PATTERNS.items():
        if seed and pattern.search(seed):
            score[name] += 3
        if any(t.startswith(w) for t in topics for w in NICHES[name][1]):
            score[name] += 2
        score[name] += min(sum(1 for t in texts if pattern.search(t)), 6)
    best = score.most_common(1)
    if best and best[0][1] >= 2:
        return best[0][0]
    if seed:
        return seed.strip().capitalize()
    specific = [t for t in topics if t not in _GENERIC_TOPICS]
    return specific[0] if specific else "Sin clasificar"


def locked(row):
    return set(json.loads(row["locked_fields"] or "[]"))


def set_unlocked(con, channel_id, values):
    """Escribe campos automáticos respetando los editados a mano."""
    row = con.execute("SELECT locked_fields FROM channels WHERE id=?", (channel_id,)).fetchone()
    if row is None:
        return
    allowed = EDITABLE + ("niche_source", "ai_classified_at")
    keep = {k: v for k, v in values.items() if k in allowed and k not in locked(row)}
    if keep:
        con.execute(f"UPDATE channels SET {', '.join(k + '=?' for k in keep)} WHERE id=?",
                    [*keep.values(), channel_id])


def edit_manual(con, channel_id, values):
    """Edición a mano: guarda y bloquea. Un valor vacío desbloquea el campo."""
    row = con.execute("SELECT locked_fields FROM channels WHERE id=?", (channel_id,)).fetchone()
    if row is None:
        return
    lock = locked(row)
    for k, v in values.items():
        if k not in EDITABLE:
            continue
        v = (v or "").strip()[:80]
        lock.add(k) if v else lock.discard(k)
        con.execute(f"UPDATE channels SET {k}=? WHERE id=?", (v or None, channel_id))
    con.execute("UPDATE channels SET locked_fields=? WHERE id=?", (json.dumps(sorted(lock)), channel_id))
    if "niche" in values and not (values["niche"] or "").strip():
        con.execute("UPDATE channels SET niche_source='' WHERE id=?", (channel_id,))
        classify_pending(con, [channel_id])


def classify_pending(con, channel_ids=None):
    """Nicho base para canales que no tienen uno puesto por la IA."""
    if channel_ids is None:
        channel_ids = [r[0] for r in con.execute("SELECT id FROM channels")]
    for cid in channel_ids:
        c = con.execute("SELECT seed_keyword, topics, description, niche_source FROM channels WHERE id=?",
                        (cid,)).fetchone()
        if c is None or c["niche_source"] == "ai":
            continue
        titles = [r[0] for r in con.execute(
            "SELECT title FROM videos WHERE channel_id=? ORDER BY views DESC LIMIT 20", (cid,))]
        niche = base_niche(c["seed_keyword"], json.loads(c["topics"] or "[]"), c["description"], titles)
        set_unlocked(con, cid, {"niche": niche, "niche_source": "local"})
