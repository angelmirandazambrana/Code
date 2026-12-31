"""Saca de «_Por clasificar» los libros de rol cuya ficha de RPGGeek dice qué tipo de libro son, o cuyo
texto dice para qué edición son («Compatible with 5th Edition»).

    python -m biblioteca_rpg.ordenar_ficha             # ensayo: lo que movería
    python -m biblioteca_rpg.ordenar_ficha --ejecutar

Un libro en «RPG/<juego>[/<edición>]/_Por clasificar» con la ficha aceptada (a mano, sola o por Haiku) pasa
a «RPG/<juego>[/<edición>]/<tipo>» si la ficha tiene una sola categoría de tipo (Core Rules, Scenario /
Adventure, Campaign Setting, Sourcebook), o a «Adventures» si no hay ficha que lo diga y el texto tiene las
frases de una aventura («an adventure for 4-6 characters of 3rd level», «read-aloud»). Solo si ya se sabe
la edición: si el juego tiene ediciones y el libro está en el «_Por clasificar» del juego entero, se queda. La ficha del catálogo se conserva (se cambia la
ruta, no se borra y crea), nunca se sobrescribe un fichero y cada movimiento queda en el registro. El
clasificador lo hace solo una vez al día.
"""

import argparse
import time

from . import config as config_mod
from .db import conectar
from .entrada import Registro, _renombrar, actualizar_catalogo
from .juegos_lotes import catalogo_juegos
from .reorganizar import POR_CLASIFICAR

# Categoría de RPGGeek -> carpeta de tipo
TIPO_DE_CATEGORIA = {
    "Core Rules (min needed to play)": "Core Rules",
    "Scenario / Adventure / Module": "Adventures",
    "Campaign Setting (game world)": "Settings",
    "Sourcebook (rules/options to enhance play)": "Supplements",
}
_HECHO: dict = {"dia": time.strftime("%Y-%m-%d")}  # al arrancar no: la primera, mañana


def tipo_de_ficha(elegido: dict) -> str | None:
    tipos = {TIPO_DE_CATEGORIA[g] for g in elegido.get("genero") or [] if g in TIPO_DE_CATEGORIA}
    return tipos.pop() if len(tipos) == 1 else None


def madre_valida(madre: str, juegos: dict) -> bool:
    """La carpeta que contiene «_Por clasificar» dice ya la edición (o el juego no tiene ediciones)."""
    for j in juegos.values():
        if not j["base"].startswith("RPG/"):
            continue
        if madre == j["base"]:
            return not j["ediciones"]
        if madre.startswith(j["base"] + "/") and madre[len(j["base"]) + 1:] in j["ediciones"]:
            return True
    return False


# Lo que dice el texto («compatible con…») -> cómo empieza la carpeta de esa edición (D&D y Pathfinder).
EDICION_DE_COMPAT = {"D&D 5e": "5e", "D&D 5e (2024)": "5e", "D&D 4e": "4e", "D&D 3.5e": "3e",
                     "Pathfinder 1e": "1e", "Pathfinder 2e": "2e"}


def edicion_por_texto(base: str, ediciones: list[str], compat: str | None) -> str | None:
    """La carpeta de edición que dice la firma del texto, si hay una sola que encaje."""
    pre = EDICION_DE_COMPAT.get(compat or "")
    if not pre or not ediciones:
        return None
    if ("D&D" in compat) != ("D&D" in base) or ("Pathfinder" in compat) != ("Pathfinder" in base):
        return None
    encajan = [e for e in ediciones if e.startswith(pre) and "Remaster" not in e]
    if compat == "D&D 5e (2024)":
        encajan = [e for e in encajan if "2024" in e]
    elif compat == "D&D 5e":
        encajan = [e for e in encajan if "2024" not in e]
    return encajan[0] if len(encajan) == 1 else None


def plan(con) -> list[tuple[int, str, str]]:
    """[(doc_id, ruta vieja, ruta nueva)]."""
    import json
    _, juegos = catalogo_juegos(con)
    por_base = {j["base"]: j["ediciones"] for j in juegos.values() if j["base"].startswith("RPG/")}
    res = []
    for f in con.execute(
            "SELECT d.id, d.ruta, d.carpeta, d.nombre, d.compat, e.datos, json_extract(t.firma, '$.aventura') AS aventura "
            "FROM docs d LEFT JOIN extra e ON e.doc_id = d.id AND e.fuente='geek' AND e.estado IN ('auto', 'aceptado') "
            "LEFT JOIN textos t ON t.doc_id = d.id "
            "WHERE d.carpeta LIKE 'RPG/%' AND d.carpeta LIKE ?", (f"%/{POR_CLASIFICAR}",)):
        madre = f["carpeta"][: -len(POR_CLASIFICAR) - 1]
        tipo = tipo_de_ficha(json.loads(f["datos"]).get("elegido") or {}) if f["datos"] else None
        if not tipo and f["aventura"]:
            tipo = "Adventures"  # sin ficha que lo diga: el texto tiene las frases de una aventura
        # «RPG/D&D/_Por clasificar» y el texto dice «for 5th Edition»: ya se sabe la edición.
        ed = edicion_por_texto(madre, por_base.get(madre, []), f["compat"]) if madre in por_base else None
        if ed:
            madre = f"{madre}/{ed}"
        if tipo and madre_valida(madre, juegos):
            res.append((f["id"], f["ruta"], f"{madre}/{tipo}/{f['nombre']}"))
        elif ed:
            res.append((f["id"], f["ruta"], f"{madre}/{POR_CLASIFICAR}/{f['nombre']}"))
    return res


def ejecutar(con, cfg, ensayo: bool = True) -> dict:
    movs = plan(con)
    cuenta = {"a_mover": len(movs), "movidos": 0, "ya_habia_otro": 0, "no_esta": 0}
    if ensayo:
        for _, viejo, nuevo in movs[:40]:
            print(f"  {viejo}\n    -> {nuevo}")
        return cuenta
    log = Registro(cfg)
    carpetas = set()
    for doc_id, viejo, nuevo in movs:
        origen, destino = cfg.raiz / viejo, cfg.raiz / nuevo
        if not origen.is_file():
            cuenta["no_esta"] += 1
            continue
        if destino.exists():
            cuenta["ya_habia_otro"] += 1
            continue
        _renombrar(origen, destino)
        log("Ordenar por la ficha", viejo, nuevo, "tipo según RPGGeek o el texto, o edición según el texto")
        with con:
            con.execute("UPDATE docs SET ruta=? WHERE id=?", (nuevo, doc_id))
        carpetas |= {viejo.rsplit("/", 1)[0], nuevo.rsplit("/", 1)[0]}
        cuenta["movidos"] += 1
    if carpetas:
        actualizar_catalogo(con, cfg, sorted(carpetas))
    return cuenta


def automatico(con, cfg) -> None:
    """Desde el bucle del clasificador, una vez al día."""
    hoy = time.strftime("%Y-%m-%d")
    if _HECHO.get("dia") == hoy:
        return
    _HECHO["dia"] = hoy
    try:
        c = ejecutar(con, cfg, ensayo=False)
        if c["movidos"]:
            print(f"Ordenados por su ficha: {c}", flush=True)
    except Exception as ex:  # que un fallo no pare el clasificador
        print(f"Ordenar por la ficha: {ex}", flush=True)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ejecutar", action="store_true")
    args = ap.parse_args(argv)
    cfg = config_mod.cargar()
    print(ejecutar(conectar(cfg.db), cfg, ensayo=not args.ejecutar))


if __name__ == "__main__":
    main()
