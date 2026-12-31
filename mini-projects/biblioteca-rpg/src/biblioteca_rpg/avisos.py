"""«¿Bien colocado?»: libros cuyo propio texto no cuadra con la carpeta donde están.

- juego: los libros de texto más parecido son todos de otro juego (textos.votar_juegos);
- edición: el texto dice «compatible con 5e» y está en la carpeta de 3.5e (D&D y Pathfinder);
- licencia: en la carpeta oficial de D&D o Pathfinder, pero con licencia de terceros (DMs Guild, OGL,
  Pathfinder Compatibility License). Las aventuras de Adventurers League no cuentan: son oficiales.

Son avisos, no se mueve nada solo: desde la web se puede mover el libro o marcar que está bien.
"""

import re

from .juegos_lotes import catalogo_juegos
from .ordenar_ficha import EDICION_DE_COMPAT, edicion_por_texto
from .reorganizar import POR_CLASIFICAR
from .textos import juego_de

CONFIANZA_JUEGO = 0.9
MOTIVOS = {"juego": "Otro juego", "edicion": "Otra edición", "licencia": "De terceros"}
RE_ADVENTURERS_LEAGUE = re.compile(r"adventure(?:rs?)? league|^(?:ddal|ccc|ddex|ddhc|ddep|ddia|ddao|dda)\W", re.I)
# Cómo nombra el texto la edición de la carpeta: si la nombra, el «compatible con» de otra edición es una
# mención de pasada (la OGL cita el SRD 3.5, una conversión dice de dónde viene…) y no se avisa.
NOMBRA_EDICION = {
    ("D&D", "5e"): re.compile(r"\b5e\b|5th[- ]edition|fifth edition", re.I),
    ("D&D", "4e"): re.compile(r"\b4e\b|4th[- ]edition|fourth edition", re.I),
    ("D&D", "3e"): re.compile(r"\b3\.5e?\b|\bv3\.5\b|3rd[- ]edition|third edition|\bd20\b", re.I),
    ("Pathfinder", "1e"): re.compile(r"\bpf1e?\b|pathfinder (?:roleplaying game|1e|first edition)", re.I),
    ("Pathfinder", "2e"): re.compile(r"\bpf2e?\b|pathfinder (?:2e|second edition)|\bremaster", re.I),
}
OFICIALES = {"RPG/D&D": "RPG/D&D 3rd Party", "RPG/Pathfinder": "RPG/Pathfinder 3rd Party"}
LICENCIAS_DE_TERCEROS = {"RPG/D&D": ("DMs Guild", "OGL"),
                         "RPG/Pathfinder": ("Pathfinder Compatibility License", "Pathfinder Infinite")}


def _edicion_parecida(ed: str, ediciones: list[str]) -> str | None:
    """«5e (Wizards of the Coast, 2014)» -> la carpeta de terceros de esa edición («5e (2014)»)."""
    pre = ed.split(" ", 1)[0]
    encajan = [e for e in ediciones if e.split(" ", 1)[0] == pre]
    return encajan[0] if len(encajan) == 1 else None


def lista(con) -> list[dict]:
    """[{doc_id, ruta, titulo, carpeta, motivo, detalle, propuesta}] sin los ya vistos ni los ya pedidos."""
    _, juegos = catalogo_juegos(con)
    ediciones = {j["base"]: j["ediciones"] for j in juegos.values()}
    vistos = {(r[0], r[1]) for r in con.execute("SELECT doc_id, motivo FROM avisos_vistos")}
    pedidos = {r[0] for r in con.execute("SELECT doc_id FROM traslados WHERE estado='pedido'")}
    res: list[dict] = []

    def poner(f, motivo, detalle, propuesta):
        if (f["id"], motivo) in vistos or f["id"] in pedidos:
            return
        res.append({"doc_id": f["id"], "ruta": f["ruta"], "titulo": f["titulo"] or f["nombre"],
                    "carpeta": f["carpeta"], "motivo": motivo, "detalle": detalle, "propuesta": propuesta})

    for f in con.execute(
            "SELECT d.id, d.ruta, d.titulo, d.nombre, d.carpeta, v.juego, v.confianza FROM votos_texto v "
            "JOIN docs d ON d.id = v.doc_id WHERE v.confianza >= ? AND v.apoyo_propio = 0", (CONFIANZA_JUEGO,)):
        if f["juego"] != juego_de(f["carpeta"]):
            poner(f, "juego", f"Su texto se parece a los libros de «{f['juego'].split('/', 1)[1]}»",
                  f"{f['juego']}/{POR_CLASIFICAR}")

    for f in con.execute(
            "SELECT id, ruta, titulo, nombre, carpeta, compat, licencia FROM docs "
            "WHERE (carpeta LIKE 'RPG/D&D%' OR carpeta LIKE 'RPG/Pathfinder%') "
            "AND (compat IS NOT NULL OR licencia IS NOT NULL)"):
        p = f["carpeta"].split("/")
        base = "/".join(p[:2])
        eds = ediciones.get(base, [])
        if len(p) < 3 or p[2] not in eds:
            continue
        resto = "/".join(p[3:])
        pre = EDICION_DE_COMPAT.get(f["compat"] or "")
        if pre and not p[2].startswith(pre):
            buena = edicion_por_texto(base, eds, f["compat"])
            familia = "D&D" if "D&D" in base else "Pathfinder"
            nombra = NOMBRA_EDICION.get((familia, p[2].split(" ", 1)[0].split("-", 1)[0]))
            if buena and nombra:
                t = con.execute("SELECT texto FROM textos WHERE doc_id=?", (f["id"],)).fetchone()
                if t and nombra.search(t[0] or ""):
                    buena = None
            if buena:
                poner(f, "edicion", f"Su texto dice que es para {f['compat']}",
                      "/".join(x for x in (base, buena, resto) if x))
        if base in OFICIALES and f["licencia"] in LICENCIAS_DE_TERCEROS[base] \
                and not RE_ADVENTURERS_LEAGUE.search(f["ruta"]) and not RE_ADVENTURERS_LEAGUE.search(f["nombre"]):
            otra = OFICIALES[base]
            ed = _edicion_parecida(p[2], ediciones.get(otra, []))
            poner(f, "licencia", f"Lleva la licencia {f['licencia']}: parece de terceros",
                  "/".join(x for x in (otra, ed or POR_CLASIFICAR, resto if ed else "") if x))
    res.sort(key=lambda a: (a["motivo"], a["carpeta"], a["titulo"]))
    return res


def cuantos(con) -> int:
    return len(lista(con))
