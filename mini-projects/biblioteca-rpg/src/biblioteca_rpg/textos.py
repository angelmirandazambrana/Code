"""El texto de las primeras páginas de cada libro: firma, búsqueda dentro de los libros y libros parecidos.

    python -m biblioteca_rpg.textos leer [--minutos N] [--limite N]   # lo que falta por leer (lento: horas)
    python -m biblioteca_rpg.textos firmas                             # rehace las firmas con lo ya leído
    python -m biblioteca_rpg.textos parecidos DOC_ID

Se guardan las 6 primeras páginas y las 2 últimas (créditos, licencia, copyright) de cada PDF, hasta
LARGO_MAX caracteres. De ahí sale:

- la **firma**: con qué juego dice ser compatible («Compatible with the Pathfinder Roleplaying Game», «for 5th
  Edition»), con qué licencia se publica (OGL, ORC, DMs Guild, Powered by the Apocalypse…) y la línea de
  copyright (año y titular). Las columnas docs.compat y docs.licencia son filtros del buscador, y la
  compatibilidad dice la edición de lo que está en «_Por clasificar» del juego entero;
- la **huella**: el mismo texto con otro fichero (otro nombre, otro escaneo del mismo PDF);
- los **parecidos**: los libros que más palabras raras comparten con este (índice de texto completo);
- el clasificador de la Entrada vota también por el contenido (ver entrada.proponer_entrada).
"""

import argparse
import hashlib
import json
import re
import sys
import time
import unicodedata
from collections import Counter
from pathlib import Path

from . import config as config_mod
from .db import conectar

PAGINAS_INICIO = 6
PAGINAS_FINAL = 2
LARGO_MAX = 14000
EBOOKS = {".epub", ".mobi", ".azw", ".azw3"}

# --- Firma -----------------------------------------------------------------------------
# (nombre, expresión). El orden importa: lo más concreto antes («Pathfinder Second Edition» antes que
# «Pathfinder»). Se buscan en el texto en minúsculas.
COMPATIBLES = [
    ("Pathfinder 2e", (r"pathfinder (?:roleplaying game )?second edition|pathfinder 2e\b|pathfinder 2nd edition|"
                       r"pathfinder second edition compatibility")),
    ("Starfinder", r"starfinder (?:roleplaying game|compatib)"),
    ("Pathfinder 1e", (r"pathfinder roleplaying game(?! second)|pathfinder rpg compatib|pathfinder compatibility license|"
                       r"compatible with (?:the )?pathfinder\b|pathfinder 1e\b")),
    ("D&D 5e (2024)", r"system reference document 5\.2|srd 5\.2|5e \(?2024\)?|2024 (?:core )?rules"),
    ("D&D 5e", (r"(?:5th|fifth) edition (?:compatible|rules|of the world|d&d|dungeons|fantasy)|"
                r"(?:compatible with|for use with|for) (?:the )?(?:5th|fifth) edition|\b5e compatible|"
                r"d&d 5e|dnd 5e")),  # el SRD 5.1 no: muchos juegos OSR citan su licencia
    ("D&D 4e", r"4th edition (?:d&d|dungeons)|\bd&d 4e\b|game system license|4e compatib"),
    ("D&D 3.5e", r"d20 system|system reference document (?:3|v3)|\b3\.5 edition|\bd&d 3\.5\b|\bd20 modern\b"),
    ("13th Age", r"13th age"),
    ("Savage Worlds", r"savage worlds"),
    ("Mutants & Masterminds", r"mutants (?:&|and) masterminds"),
    ("Cypher System", r"cypher system"),
    ("Fate", r"powered by fate|fate core|fate accelerated"),
    ("Powered by the Apocalypse", r"powered by the apocalypse"),
    ("Forged in the Dark", r"forged in the dark"),
    ("Dungeon Crawl Classics", r"dungeon crawl classics|\bdcc rpg\b"),
    ("Old-School Essentials", r"old-school essentials|\bose\b compatible"),
    ("Labyrinth Lord", r"labyrinth lord"),
    ("Swords & Wizardry", r"swords (?:&|and) wizardry"),
    ("OSRIC", r"\bosric\b"),
    ("Basic Fantasy", r"basic fantasy role-?playing"),
    ("Mörk Borg", r"m[öo]rk borg"),
    ("Mothership", r"mothership"),
    ("Shadowdark", r"shadowdark"),
    ("Call of Cthulhu", r"call of cthulhu"),
    ("Year Zero Engine", r"year zero engine"),
    ("Tunnels & Trolls", r"tunnels (?:&|and) trolls"),
    ("Traveller", r"\btraveller\b"),
    ("Cepheus Engine", r"cepheus engine"),
    ("GURPS", r"\bgurps\b"),
    ("Hero System", r"hero system"),
    ("Warhammer Fantasy Roleplay", r"warhammer fantasy roleplay"),
    ("Index Card RPG", r"index card rpg|\bicrpg\b"),
    ("Into the Odd", r"into the odd"),
    ("Cairn", r"\bcairn\b"),
    ("Knave", r"\bknave\b"),
    ("Black Hack", r"the black hack"),
]
# Solo cuenta si el texto dice que es compatible o para ese juego (no si lo nombra de pasada).
RE_DICE_COMPAT = re.compile(
    r"compatib|for use with|for the (?:world's|world.s)|requires the|license|licence|trademark|designed for|"
    r"powered by|uses the|system reference|open game|game system", re.I)
LICENCIAS = [
    ("OGL", r"open game license|ogl v?1\.0a|\bogl\b"),
    ("ORC", r"\borc license\b|open rpg creative"),
    ("Creative Commons", r"creative commons|cc[- ]by"),
    ("DMs Guild", r"dungeon masters guild|dms ?guild|community content agreement for dungeon"),
    ("Pathfinder Infinite", r"pathfinder infinite|starfinder infinite"),
    ("Storytellers Vault", r"storytellers vault"),
    ("Miskatonic Repository", r"miskatonic repository"),
    ("Chronicle System", r"chronicle system community"),
    ("Pathfinder Compatibility License", r"pathfinder (?:roleplaying game )?compatibility license"),
    ("d20 System Trademark License", r"d20 system trademark"),
    ("Game System License (4e)", r"game system license"),
    ("Savage Worlds Fan License", r"savage worlds (?:fan|adventure edition) license|pinnacle entertainment group.{0,60}license"),
    ("Powered by the Apocalypse", r"powered by the apocalypse"),
    ("Forged in the Dark", r"forged in the dark"),
]
_COMPAT = [(n, re.compile(e)) for n, e in COMPATIBLES]
_LIC = [(n, re.compile(e)) for n, e in LICENCIAS]
RE_COPYRIGHT = re.compile(
    r"(?:©|\(c\)|copyright)\s*(?:©\s*)?((?:19[6-9]|20[0-4])\d)(?:\s*[-–,/]\s*(?:(?:19|20)?\d{2,4}))*,?\s*"
    r"(?:by\s+)?([A-Z][\w&.,'’ -]{2,60}?)(?=\s*(?:\.|,|;|all rights|$|\n))", re.I)


def firma(texto: str) -> dict:
    """{"compat": [juegos], "licencia": [licencias], "copyright": {"anio", "titular"} | None}."""
    t = (texto or "").lower()
    compat = []
    for nombre, er in _COMPAT:
        for m in er.finditer(t):
            entorno = t[max(m.start() - 120, 0): m.end() + 120]
            if RE_DICE_COMPAT.search(entorno):
                compat.append(nombre)
                break
    # «D&D 5e (2024)» incluye «D&D 5e»; Pathfinder 2e también nombra «Pathfinder Roleplaying Game».
    if "D&D 5e (2024)" in compat and "D&D 5e" in compat:
        compat.remove("D&D 5e")
    if "Pathfinder 2e" in compat and "Pathfinder 1e" in compat and "first edition" not in t:
        compat.remove("Pathfinder 1e")
    licencia = [n for n, er in _LIC if er.search(t)]
    # Dónde empieza el texto de la OGL: lo que va detrás es la sección 15 (los copyright de las obras
    # de las que deriva, y al final el del propio libro).
    m_ogl = RE_TEXTO_OGL.search(texto or "")
    inicio_ogl = m_ogl.start() if m_ogl else None
    copys = []
    for m in RE_COPYRIGHT.finditer(texto or ""):
        titular = " ".join(m.group(2).split()).strip(" .,-")
        if len(titular) >= 3 and not re.fullmatch(r"(?i)the|by|all|\d+", titular):
            c = {"anio": int(m.group(1)), "titular": titular[:80]}
            if inicio_ogl is not None and m.start() > inicio_ogl:
                c["ogl"] = True
            if c not in copys:
                copys.append(c)
    copy = {k: v for k, v in copys[0].items() if k != "ogl"} if copys else None
    return {"compat": compat, "licencia": licencia, "copyright": copy, "copyrights": copys[:12],
            "aventura": es_aventura(texto or "")}


_NUM = r"(?:\d{1,2}|one|two|three|four|five|six|seven|eight)"
_NIVEL = r"(?:st|nd|rd|th)?"
# Frases de las aventuras: «an adventure for…», «for 4-6 characters», «characters of 3rd level»,
# «5th-level PCs», «read-aloud», «boxed text». Con dos distintas, en el 92 % de los libros ya colocados
# es una aventura (los demás suelen ser aventuras en la carpeta de suplementos).
RE_AVENTURA = re.compile(
    r"\ban? (?:[\w-]+ ){0,4}adventure for\b"
    rf"|\bfor {_NUM}\s*(?:-|–|to)\s*{_NUM}\s+(?:player )?(?:characters|pcs|adventurers|players)"
    rf"|\bcharacters? of (?:levels? )?{_NUM}{_NIVEL}(?:\s*(?:-|–|to)\s*{_NUM}{_NIVEL})?[- ]level"
    r"|\b(?:\d{1,2}(?:st|nd|rd|th)|first|second|third|fourth|fifth)[- ]level (?:characters|pcs|adventurers|party)"
    r"|\bread[- ]aloud\b|\bboxed text\b", re.I)


def es_aventura(texto: str) -> bool:
    return len({m.group(0).lower()[:12] for m in RE_AVENTURA.finditer(texto)}) >= 2


RE_TEXTO_OGL = re.compile(r"open game license version|the following text is the property of wizards", re.I)


def del_copyright(f: dict, ruta: str, conocidas: dict[str, str]) -> dict:
    """{"anio", "editorial"} que dice el copyright del propio libro (vacío si no se sabe).

    conocidas: editoriales.clave(forma) -> nombre, de las editoriales que ya hay en el catálogo; un
    titular que no está ahí (un autor, «All Rights Reserved»…) da el año pero no la editorial."""
    from .editoriales import clave
    from .texto_pdf import es_de_wotc
    copys = f.get("copyrights") or ([f["copyright"]] if f.get("copyright") else [])

    def de_licencia(c):
        t = c["titular"].lower()
        if "wizards" in t:
            return not es_de_wotc(ruta)
        if "paizo" in t:
            return not ruta.startswith(("RPG/Pathfinder/", "RPG/Starfinder/"))
        return False

    propios = [c for c in copys if not c.get("ogl") and not de_licencia(c)]
    tras_ogl = [c for c in copys if c.get("ogl") and not de_licencia(c)]
    elegido = propios[0] if propios else (tras_ogl[-1] if tras_ogl else None)
    if not elegido or not 1970 <= elegido["anio"] <= time.localtime().tm_year:
        return {}
    res = {"anio": elegido["anio"]}
    # La editorial: el primer titular de los buenos que sea una editorial conocida.
    for c in (propios or tras_ogl[::-1]):
        k = clave(c["titular"])
        if len(k) >= 4 and k in conocidas:
            res["editorial"] = conocidas[k]
            break
    return res


def huella(texto: str) -> str | None:
    """Del texto sin la portada (lo que va tras los primeros 400 caracteres): mismo libro, otro fichero."""
    letras = re.sub(r"[^a-z0-9]+", "", (texto or "").lower())
    cuerpo = letras[400:4400]
    return hashlib.sha1(cuerpo.encode()).hexdigest()[:20] if len(cuerpo) >= 1500 else None


# --- Leer ------------------------------------------------------------------------------

def leer_pdf(ruta: str) -> dict:
    """(En un proceso aparte.) El texto de las primeras y últimas páginas."""
    import pymupdf
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    if Path(ruta).suffix.lower() in EBOOKS:
        return {"texto": ""}  # contar las páginas de un ebook obliga a maquetarlo entero
    with pymupdf.open(ruta) as doc:
        n = doc.page_count
        paginas = list(range(min(PAGINAS_INICIO, n)))
        paginas += [i for i in range(max(n - PAGINAS_FINAL, 0), n) if i not in paginas]
        partes = []
        for i in paginas:
            partes.append(" ".join(doc[i].get_text().split()))
            if sum(map(len, partes)) > LARGO_MAX:
                break
    return {"texto": "\n".join(partes)[:LARGO_MAX]}


def guardar(con, doc_id: int, texto: str | None, error: str | None = None) -> dict:
    f = firma(texto or "")
    with con:
        # UPSERT y no REPLACE: así salta el disparador de actualización del índice de texto.
        con.execute("INSERT INTO textos (doc_id, texto, firma, huella, leido_en, error) VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(doc_id) DO UPDATE SET texto=excluded.texto, firma=excluded.firma, "
                    "huella=excluded.huella, leido_en=excluded.leido_en, error=excluded.error",
                    (doc_id, texto or "", json.dumps(f, ensure_ascii=False), huella(texto or ""), int(time.time()),
                     error))
        con.execute("UPDATE docs SET compat=?, licencia=? WHERE id=?",
                    (f["compat"][0] if f["compat"] else None, f["licencia"][0] if f["licencia"] else None, doc_id))
    return f


def leer(con, cfg, minutos: float | None = None, limite: int | None = None, solo: list[str] | None = None) -> dict:
    """Lee los libros que aún no tienen texto guardado (los más nuevos primero), con un tiempo máximo."""
    from .indexador import en_paralelo
    sql = ("SELECT id, ruta FROM docs WHERE portada <> -1 AND lower(ruta) LIKE '%.pdf' "
           "AND NOT EXISTS (SELECT 1 FROM textos t WHERE t.doc_id = docs.id)")
    params: list = []
    if solo:
        sql += " AND (" + " OR ".join("ruta LIKE ?" for _ in solo) + ")"
        params += [s.strip("/") + "/%" for s in solo]
    sql += " ORDER BY llegado_en DESC, id"
    if limite:
        sql += f" LIMIT {int(limite)}"
    pendientes = [(r["id"], r["ruta"]) for r in con.execute(sql, params)]
    if not pendientes:
        return {"leidos": 0}
    fin = time.time() + minutos * 60 if minutos else None
    if fin:  # lo que quepa en el tiempo (a ~3 por segundo y proceso; el resto, en la siguiente pasada)
        pendientes = pendientes[: int(minutos * 60 * 3 * max(cfg.procesos, 1))]
    print(f"Texto de los libros: {len(pendientes)} por leer (procesos: {cfg.procesos})", flush=True)
    cuenta = Counter()
    inicio = time.time()

    def al_acabar(doc_id, res=None, error=None):
        guardar(con, doc_id, (res or {}).get("texto"), error and str(error)[:300])
        cuenta["errores" if error else "leidos"] += 1
        n = cuenta["leidos"] + cuenta["errores"]
        if n % 500 == 0:
            print(f"  {n}/{len(pendientes)}  ({n / (time.time() - inicio):.1f}/s)", flush=True)

    en_paralelo(cfg, pendientes, leer_pdf, lambda doc_id, rel: (str(cfg.raiz / rel),), al_acabar)
    return dict(cuenta)


def rehacer_firmas(con, desde: int = 0, tanda: int = 200) -> int:
    """Rehace firma y huella de todos los textos, por tandas de doc_id: los textos juntos no caben en memoria.
    `desde` permite seguir donde se quedó una pasada cortada."""
    n, ultimo = 0, desde
    while True:
        filas = con.execute("SELECT doc_id, texto FROM textos WHERE doc_id > ? ORDER BY doc_id LIMIT ?",
                            (ultimo, tanda)).fetchall()
        if not filas:
            return n
        with con:
            for doc_id, texto in filas:
                f = firma(texto)
                con.execute("UPDATE textos SET firma=?, huella=? WHERE doc_id=?",
                            (json.dumps(f, ensure_ascii=False), huella(texto), doc_id))
                con.execute("UPDATE docs SET compat=?, licencia=? WHERE id=?",
                            (f["compat"][0] if f["compat"] else None,
                             f["licencia"][0] if f["licencia"] else None, doc_id))
        n += len(filas)
        ultimo = filas[-1][0]
        if n % 5000 < tanda:
            print(f"  {n} firmas (hasta doc {ultimo})", flush=True)


# --- Parecidos -------------------------------------------------------------------------

_VACIAS = set("""
the and for that with this from your you are not have can its they will their which into each when all one
any more other may also but has his her them our out what who how use used using such than then there these
those were been being would could should must only some very just over under upon about after before while
where most many much both same own each per via del los las una por con para que como sus este esta pero
page pages chapter table contents credits copyright rights reserved license game games book books edition
""".split())  # noqa: SIM905
RE_PALABRA = re.compile(r"[a-z]{4,}")


def palabras_raras(con, texto: str, n: int = 24) -> list[str]:
    """Las palabras del texto que menos libros tienen (pero al menos dos): las que dicen de qué va."""
    plano = unicodedata.normalize("NFKD", (texto or "").lower()).encode("ascii", "ignore").decode()
    cuenta = Counter(w for w in RE_PALABRA.findall(plano) if w not in _VACIAS)
    candidatas = [w for w, _ in cuenta.most_common(300)]
    if not candidatas:
        return []
    marcas = ",".join("?" * len(candidatas))
    df = dict(con.execute(f"SELECT term, doc FROM textos_vocab WHERE term IN ({marcas})", candidatas).fetchall())
    utiles = [w for w in candidatas if 2 <= df.get(w, 0) <= 400]
    return sorted(utiles, key=lambda w: (df[w], -cuenta[w]))[:n]


def parecidos_a_texto(con, texto: str, n: int = 8, excluir: int | None = None) -> list[dict]:
    """[{doc_id, carpeta, puntos}] de los libros cuyo texto más se parece."""
    raras = palabras_raras(con, texto)
    if len(raras) < 4:
        return []
    consulta = " OR ".join(f'"{w}"' for w in raras)
    filas = con.execute(
        "SELECT d.id, d.carpeta, bm25(textos_fts) AS r FROM textos_fts JOIN docs d ON d.id = textos_fts.rowid "
        "WHERE textos_fts MATCH ? ORDER BY r LIMIT ?", (consulta, n + 1)).fetchall()
    return [{"doc_id": f["id"], "carpeta": f["carpeta"], "puntos": -f["r"]} for f in filas if f["id"] != excluir][:n]


def parecidos(con, doc_id: int, n: int = 8) -> list[dict]:
    fila = con.execute("SELECT texto FROM textos WHERE doc_id=?", (doc_id,)).fetchone()
    return parecidos_a_texto(con, fila[0], n, excluir=doc_id) if fila and fila[0] else []


def mismo_texto(con, doc_id: int) -> list[int]:
    """Otros ficheros con el mismo texto (otro nombre u otra copia del mismo libro)."""
    return [r[0] for r in con.execute(
        "SELECT t2.doc_id FROM textos t1 JOIN textos t2 ON t2.huella = t1.huella AND t2.doc_id <> t1.doc_id "
        "WHERE t1.doc_id=? AND t1.huella IS NOT NULL LIMIT 10", (doc_id,))]


def votar_carpeta(con, texto: str, vecinos: int = 12) -> dict:
    """Como clasificador.proponer, pero por el contenido: la carpeta de los libros de texto más parecido."""
    from .clasificador import _valida
    vacio = {"propuesta": None, "confianza": 0.0, "apoyos": 0, "alternativas": []}
    filas = [f for f in parecidos_a_texto(con, texto, vecinos) if _valida(f["carpeta"])]
    if not filas:
        return vacio
    mejor = filas[0]["puntos"] or 1
    votos: Counter = Counter()
    apoyos: Counter = Counter()
    for f in filas:
        votos[f["carpeta"]] += (f["puntos"] / mejor) ** 3
        apoyos[f["carpeta"]] += 1
    total = sum(votos.values())
    orden = votos.most_common()
    return {"propuesta": orden[0][0], "confianza": round(orden[0][1] / total, 3), "apoyos": apoyos[orden[0][0]],
            "alternativas": [[c, round(v / total * 100)] for c, v in orden[:5]]}


def juego_de(carpeta: str) -> str | None:
    """La carpeta base del juego de rol de una carpeta («RPG/Kult/Supplements» -> «RPG/Kult»)."""
    p = (carpeta or "").split("/")
    if len(p) < 2 or p[0] != "RPG" or p[1].startswith(("_", "0")):
        return None
    return "/".join(p[:2])


def votar_juego(con, doc_id: int, texto: str, carpeta: str, vecinos: int = 12) -> dict | None:
    """{"juego", "confianza", "apoyo_propio"} según los libros de texto más parecido (sin contarse a sí
    mismo ni a sus copias). None si no hay bastantes parecidos."""
    misma = set(mismo_texto(con, doc_id)) | {doc_id}
    filas = [f for f in parecidos_a_texto(con, texto, vecinos + 6)
             if f["doc_id"] not in misma and juego_de(f["carpeta"])][:vecinos]
    if len(filas) < 3:
        return None
    mejor = filas[0]["puntos"] or 1
    votos: Counter = Counter()
    for f in filas:
        votos[juego_de(f["carpeta"])] += (f["puntos"] / mejor) ** 3
    total = sum(votos.values())
    juego, v = votos.most_common(1)[0]
    return {"juego": juego, "confianza": round(v / total, 3),
            "apoyo_propio": round(votos.get(juego_de(carpeta), 0) / total, 3)}


def votar_juegos(con, minutos: float | None = None, limite: int | None = None) -> dict:
    """Vota el juego de los libros de rol con texto que aún no tienen voto (o cuyo texto es más nuevo)."""
    t0 = time.time()
    filas = con.execute(
        "SELECT d.id, d.carpeta, t.texto FROM docs d JOIN textos t ON t.doc_id = d.id "
        "LEFT JOIN votos_texto v ON v.doc_id = d.id "
        "WHERE d.carpeta LIKE 'RPG/%' AND length(t.texto) >= 800 AND (v.doc_id IS NULL OR v.calculado_en < t.leido_en) "
        "ORDER BY d.id DESC" + (f" LIMIT {int(limite)}" if limite else "")).fetchall()
    n = 0
    for f in filas:
        if minutos and time.time() - t0 > minutos * 60:
            break
        if not juego_de(f["carpeta"]):
            continue
        r = votar_juego(con, f["id"], f["texto"], f["carpeta"]) or {"juego": None, "confianza": None,
                                                                    "apoyo_propio": None}
        with con:
            con.execute("INSERT INTO votos_texto (doc_id, juego, confianza, apoyo_propio, calculado_en) "
                        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(doc_id) DO UPDATE SET juego=excluded.juego, "
                        "confianza=excluded.confianza, apoyo_propio=excluded.apoyo_propio, "
                        "calculado_en=excluded.calculado_en",
                        (f["id"], r["juego"], r["confianza"], r["apoyo_propio"], int(time.time())))
        n += 1
    return {"votados": n, "pendientes": len(filas) - n}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("orden", choices=["leer", "firmas", "parecidos", "votar"])
    ap.add_argument("doc_id", nargs="?", type=int)
    ap.add_argument("--minutos", type=float)
    ap.add_argument("--limite", type=int)
    args = ap.parse_args(argv)
    cfg = config_mod.cargar()
    con = conectar(cfg.db)
    if args.orden == "leer":
        # Una sola lectura a la vez (la grande a mano y la del ciclo del indexador no se pisan).
        import fcntl
        candado = open(cfg.datos / "textos.lock", "w")  # noqa: SIM115
        try:
            fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("Ya hay otra lectura de textos en marcha")
            sys.exit(0)
        print(leer(con, cfg, args.minutos, args.limite))
    elif args.orden == "firmas":
        print("firmas rehechas:", rehacer_firmas(con, args.doc_id or 0))
    elif args.orden == "votar":
        print("Juego por el texto:", votar_juegos(con, args.minutos, args.limite))
    else:
        for p in parecidos(con, args.doc_id):
            ruta = con.execute("SELECT ruta FROM docs WHERE id=?", (p["doc_id"],)).fetchone()[0]
            print(f"  {p['puntos']:6.1f}  {ruta}")
    sys.exit(0)


if __name__ == "__main__":
    main()
