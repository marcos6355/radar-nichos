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
    "Ciencia y espacio": (r"science|ciencia|space\b|espacio|universe|universo|planet|physics|f[ií]sica|nasa|galax|"
                          r"exoplanet|dark matter|solar system|fermi paradox|pulsar|magnetar|black hole|agujero negro|"
                          r"astronom|cosmos|quantum|cu[aá]ntic|voyager|telescope|big bang|biolog|chemistry|qu[ií]mica|jwst|"
                          r"james webb|webb\b|asteroid|meteor|eclipse", ()),
    "Geografía y países": (r"geograph|geograf|countries|pa[ií]ses|country comparison|mapas?\b|maps?\b", ()),
    "Finanzas y negocios": (r"financ|finanzas|money|dinero|invest|invert|stocks?\b|bolsa|crypto|cripto|business|negocio|"
                            r"econom|millionaire|millonario|passive income|housing market|mortgage|hipoteca|recession|"
                            r"recesi[oó]n|depression|inflation|inflaci[oó]n|monetary|central bank|banco central|"
                            r"interest rates?|trade deficit|supply chain|inequalit|desigualdad|gdp\b|\bdebt\b|deuda|"
                            r"taxes|impuestos|wealth|riqueza|capitalis|market crash|stock market|banks?\b|banking|"
                            r"mercado|retirement|jubilaci[oó]n|credit score|bitcoin|ethereum|blockchain|fiat|currency|divisas?\b|"
                            r"compound interest|inter[eé]s compuesto|billionaires?|multimillonario|get rich|"
                            r"\brich\b|\bpoor\b|pobreza|\bpobre|\bricos?\b|salary|sueldo|salario|entrepreneur|emprendi|"
                            r"marketing|dropship|side hustle|brands?\b|marcas?\b|bankrupt|quiebra|e-?commerce|startup|"
                            r"shopify|freelanc|copywrit|\bsales\b|ventas", ("Business",)),
    "Inmobiliaria": (r"real estate|inmobiliari|first house|first home|buy a house|buying a house|comprar (una )?casa|"
                     r"landlord|propietario|alquiler|\brent(ing)?\b|property|propiedades|airbnb|home ?buying", ()),
    "Tecnología e IA": (r"tech|tecnolog|artificial intelligence|inteligencia artificial|chatgpt|iphone|gadget|software|"
                        r"ai news|\bai\b|cybersecurity|ciberseguridad|hacking|internet\b|algorithm|algoritmo", ("Technology",)),
    "Psicología y desarrollo": (r"psycholog|psicolog|stoic|estoic|motivat|motivaci[oó]n|self improvement|mindset|"
                                r"disciplin|h[aá]bitos|psychoanaly|freud|jung\b|therapy|terapia|cognitive|brain|"
                                r"cerebro|philosoph|filosof|personality|narcissis|anxiety|ansiedad", ()),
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
    "Política y actualidad": (r"politic|pol[ií]tic|election|elecci[oó]n|government|gobierno|geopolit|ukraine|ucrania|"
                              r"russia|rusia|israel|trump|news\b|noticias|sanction|diplomac|war in|guerra de",
                              ("Politics", "Society")),
    "Deportes": (r"soccer|football|f[uú]tbol|nba\b|basketball|baloncesto|nfl\b|ufc\b|boxing|boxeo|tennis|tenis|"
                 r"olympic|ol[ií]mpic|sports?\b|deportes?\b|formula 1|\bf1\b|messi|ronaldo|athlete", ("Sport",)),
    "Humor y comedia": (r"comedy|comedia|funny|humor|prank|bromas?\b|memes?\b|sketch|stand.?up|parody|parodia|"
                        r"try not to laugh", ("Humour",)),
    "Educación y aprendizaje": (r"learn|aprend|tutorial|course|curso|lesson|lecci[oó]n|how to study|language|idioma|"
                                r"english lesson|programming|programaci[oó]n|math\b|matem[aá]tic|grammar", ("Education",)),
    "Hogar y manualidades": (r"diy\b|home improvement|renovation|reforma|garden|jard[ií]n|crafts?\b|manualidades|"
                             r"woodworking|carpinter|interior design|decoraci[oó]n|cleaning|limpieza", ()),
}
OTHER = "Otros"   # lo que ninguna regla reconoce: nunca se usa la frase de búsqueda como nombre de nicho

# RPM = dólares que cobra el creador por cada 1.000 visitas con anuncios. Valores ORIENTATIVOS para vídeos largos
# con público de países de renta alta; en español o con público de países con menos publicidad, bastante menos.
RPM_TIERS = {"Bajo": (1.0, 3.0), "Medio": (3.0, 8.0), "Alto": (8.0, 20.0)}
RPM_BY_NICHE = {
    "Finanzas y negocios": "Alto", "Inmobiliaria": "Alto",
    "Tecnología e IA": "Medio", "Educación y aprendizaje": "Medio", "Psicología y desarrollo": "Medio",
    "Salud y fitness": "Medio", "Ciencia y espacio": "Medio", "Política y actualidad": "Medio", "Historia": "Medio",
    "Geografía y países": "Medio", "True crime": "Medio", "Motor": "Medio", "Hogar y manualidades": "Medio",
    "Cocina": "Medio", "Viajes": "Medio", "Misterio y conspiración": "Medio",
    "Mitología y religión": "Bajo", "Infantil": "Bajo", "Música": "Bajo", "Videojuegos": "Bajo", "Humor y comedia": "Bajo",
    "Relajación y sueño": "Bajo", "Animación": "Bajo", "Historias narradas": "Bajo", "Terror y relatos": "Bajo",
    "Películas y series": "Bajo", "Curiosidades y rankings": "Bajo", "Naturaleza y animales": "Bajo",
    "Desastres y supervivencia": "Bajo", "Deportes": "Bajo", OTHER: "Bajo",
}


def rpm_estimate(tier, niche, locked_fields="[]"):
    """RPM estimado del canal: el que puso la IA o tú a mano, y si no, el típico de su nicho.
    Devuelve {"tier", "low", "high", "source"} (source: manual / ia / nicho) o None."""
    source = "nicho"
    if tier in RPM_TIERS:
        source = "manual" if "estimated_rpm_tier" in json.loads(locked_fields or "[]") else "ia"
    else:
        tier = RPM_BY_NICHE.get(niche)
    if tier not in RPM_TIERS:
        return None
    low, high = RPM_TIERS[tier]
    return {"tier": tier, "low": low, "high": high, "source": source}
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
    return best[0][0] if best and best[0][1] >= 2 else OTHER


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


def normalize(con):
    """Los nichos tienen que ser de la lista general. Un canal con un nombre de otro tipo (la frase de una
    búsqueda, un nombre libre de la IA de una versión anterior) vuelve a clasificarse, y la IA lo repetirá.
    Lo editado a mano no se toca. Devuelve cuántos canales cambiaron."""
    valid = set(NICHES) | {OTHER}
    n = 0
    for row in con.execute("SELECT id, niche, locked_fields FROM channels").fetchall():
        if row["niche"] in valid or "niche" in json.loads(row["locked_fields"] or "[]"):
            continue
        con.execute("UPDATE channels SET niche_source='', ai_classified_at=NULL WHERE id=?", (row["id"],))
        n += 1
    classify_pending(con)
    return n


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
