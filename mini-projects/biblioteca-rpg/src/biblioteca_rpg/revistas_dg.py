"""Las revistas de Decision Games (Strategy & Tactics, World at War, Modern War) y su material oficial gratuito.

Cada número de la revista trae un wargame. Decision Games publica las reglas al día («E-Rules») y los módulos de
Vassal en su Drive; en la biblioteca están en «Wargames/Decision Games/_E-Rules oficiales» y «_Vassal oficiales».
Sus ficheros empiezan por el código del número: S250 (Strategy & Tactics 250), W85 (World at War 85), M15
(Modern War 15). Con ese código se cruzan: la ficha de un número enseña sus reglas y su módulo, y la de unas
reglas, el número de la revista del que salen.
"""

import re
import time
from pathlib import Path

DG = "Wargames/Decision Games"
CARPETAS_OFICIALES = {"E-Rules": f"{DG}/_E-Rules oficiales", "Vassal": f"{DG}/_Vassal oficiales"}
REVISTAS = {
    "S": ("Strategy & Tactics", "Magazines/Strategy and Tactics Magazine", r"^(?:S&T|ST)\s*0*(\d{1,3})(?!\d)"),
    "W": ("World at War", "Magazines/World at war", r"^World at War\s*0*(\d{1,3})(?!\d)"),
    "M": ("Modern War", "Magazines/Modern War", r"^(?:Modern War|MW)\s*0*(\d{1,3})(?!\d)"),
}
# «S250 …», «W100-CIE4…», «M15-S315 RedTide…», «CIE W97-W98-W99-W100 Scenario Rules»: el código va al principio
# del nombre o tras un espacio, un guion o un guion bajo, y no le sigue otra cifra.
CODIGO = re.compile(r"(?:^|[\s_-])([SWM])[-_]?0*(\d{1,3})(?!\d)")
REFRESCO = 600  # segundos que vale la lista de ficheros oficiales antes de volver a leer las carpetas


def numero_revista(ruta: str) -> tuple[str, int] | None:
    """(«S», 250) si la ruta es un número de una revista de Decision Games."""
    carpeta, _, nombre = ruta.rpartition("/")
    for letra, (_, base, patron) in REVISTAS.items():
        if carpeta.lower() == base.lower():
            m = re.match(patron, nombre, re.I)
            return (letra, int(m.group(1))) if m else None
    return None


def codigos_oficiales(nombre: str) -> set[tuple[str, int]]:
    """Los números de revista a los que corresponde un fichero oficial, por su nombre."""
    return {(m.group(1), int(m.group(2))) for m in CODIGO.finditer(Path(nombre).stem)}


def es_oficial(ruta: str) -> bool:
    return any(ruta.startswith(base + "/") for base in CARPETAS_OFICIALES.values())


_cache: dict = {}


def ficheros_oficiales(raiz: Path) -> dict[tuple[str, int], list[dict]]:
    """Código -> ficheros oficiales que lo llevan (de las dos carpetas), leído del disco cada 10 minutos."""
    ahora = time.time()
    if _cache.get("raiz") == raiz and ahora - _cache.get("en", 0) < REFRESCO:
        return _cache["mapa"]
    mapa: dict[tuple[str, int], list[dict]] = {}
    for clase, base in CARPETAS_OFICIALES.items():
        carpeta = raiz / base
        if not carpeta.is_dir():
            continue
        for p in sorted(carpeta.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(carpeta)
            for cod in codigos_oficiales(p.name):
                mapa.setdefault(cod, []).append({
                    "clase": clase, "nombre": p.name, "ruta": f"{base}/{rel.as_posix()}",
                    # «ITALIAN», «SPANISH», «Japanese»…: se dice de qué subcarpeta sale si no es la de la serie.
                    "sub": rel.parent.as_posix() if len(rel.parts) > 2 else "",
                })
    _cache.update(raiz=raiz, en=ahora, mapa=mapa)
    return mapa


def nombre_numero(cod: tuple[str, int]) -> str:
    return f"{REVISTAS[cod[0]][0]} {cod[1]}"


def material(con, raiz: Path, ruta: str) -> dict | None:
    """Lo que la ficha enseña: para un número de revista, sus reglas y módulos; para un fichero oficial,
    el número (o números) de la revista y el resto de su material. None si la ruta no es de ninguno de los dos."""
    if es_oficial(ruta):
        codigos = sorted(codigos_oficiales(ruta.rpartition("/")[2]))
    else:
        cod = numero_revista(ruta)
        codigos = [cod] if cod else []
    if not codigos:
        return None
    mapa = ficheros_oficiales(raiz)
    numeros = []
    for cod in codigos:
        oficiales = [f for f in mapa.get(cod, []) if f["ruta"] != ruta]
        letra, n = cod
        _, base, patron = REVISTAS[letra]
        revistas = [r for r in con.execute("SELECT id, ruta, nombre FROM docs WHERE carpeta=? COLLATE NOCASE", (base,))
                    if (m := re.match(patron, r["nombre"], re.I)) and int(m.group(1)) == n and r["ruta"] != ruta]
        if not oficiales and not revistas:
            continue
        ids = {r["ruta"]: r["id"] for r in con.execute(
            f"SELECT id, ruta FROM docs WHERE ruta IN ({','.join('?' * len(oficiales))})",
            [f["ruta"] for f in oficiales])} if oficiales else {}
        numeros.append({
            "titulo": nombre_numero(cod),
            "revistas": [dict(r) for r in revistas],
            "reglas": [{**f, "doc_id": ids.get(f["ruta"])} for f in oficiales if f["clase"] == "E-Rules"],
            "vassal": [{**f, "doc_id": ids.get(f["ruta"])} for f in oficiales if f["clase"] == "Vassal"],
        })
    return {"numeros": numeros} if numeros else None
