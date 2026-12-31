"""Webs de referencia sobre rol y wargames: datos, noticias, herramientas, comunidades, tiendas y descargas.

La lista es personal (sale de los marcadores del navegador) y vive solo en la base de datos, no en el código:

    python -m biblioteca_rpg.enlaces cargar enlaces.json   # añade o pone al día (por URL)
    python -m biblioteca_rpg.enlaces listar

El JSON es una lista de {"seccion", "grupo", "nombre", "url", "nota"}. En la web, /enlaces la enseña junto con
los canales de Telegram, y deja añadir y quitar enlaces.
"""

import argparse
import json
import time
from urllib.parse import urlparse

from . import config as config_mod
from .db import conectar

SECCIONES = {
    "datos": ("Bases de datos y referencia", "Catálogos de productos, wikis y listas: de aquí salen títulos, años y códigos."),
    "noticias": ("Noticias, blogs y opinión", "Novedades del sector, reseñas, artículos y blogs."),
    "herramientas": ("Herramientas y ayudas para el máster", "Generadores, mapas, fichas y consejos de juego."),
    "comunidad": ("Foros y comunidades", "Foros, clubes y partidas."),
    "tiendas": ("Tiendas y fabricantes", "PDF, libros, miniaturas y escenografía."),
    "descargas": ("Archivos y descargas", "Archivos de PDF y hilos de descargas."),
}
GRUPOS = ["Rol", "D&D", "Traveller", "Warhammer", "Wargames y miniaturas", "Revistas", "Papercraft y escenografía",
          "General"]


def valida(url: str) -> bool:
    u = urlparse((url or "").strip())
    return u.scheme in ("http", "https") and bool(u.netloc)


def guardar(con, filas: list[dict]) -> int:
    """Añade o pone al día (por URL). Devuelve cuántas filas se escribieron."""
    ahora = int(time.time())
    n = 0
    with con:
        for f in filas:
            url = (f.get("url") or "").strip()
            if not valida(url) or f.get("seccion") not in SECCIONES or not (f.get("nombre") or "").strip():
                continue
            con.execute(
                "INSERT INTO enlaces (seccion, grupo, nombre, url, nota, creado_en) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(url) DO UPDATE SET seccion=excluded.seccion, grupo=excluded.grupo, "
                "nombre=excluded.nombre, nota=excluded.nota",
                (f["seccion"], (f.get("grupo") or "").strip() or None, f["nombre"].strip(), url,
                 (f.get("nota") or "").strip() or None, ahora))
            n += 1
    return n


def _orden_grupo(g: str | None) -> tuple:
    return (GRUPOS.index(g) if g in GRUPOS else len(GRUPOS), (g or "").lower())


def por_secciones(con) -> list[dict]:
    """[{clave, titulo, ayuda, grupos: [(grupo, [enlaces])]}] en el orden de SECCIONES."""
    filas = con.execute("SELECT * FROM enlaces ORDER BY nombre COLLATE NOCASE").fetchall()
    res = []
    for clave, (titulo, ayuda) in SECCIONES.items():
        grupos: dict = {}
        for f in filas:
            if f["seccion"] == clave:
                grupos.setdefault(f["grupo"], []).append(f)
        res.append({"clave": clave, "titulo": titulo, "ayuda": ayuda, "n": sum(map(len, grupos.values())),
                    "grupos": sorted(grupos.items(), key=lambda g: _orden_grupo(g[0]))})
    return res


def enlace_telegram(canal: str) -> str | None:
    """Un canal por id (-1001234567890) se abre con t.me/c/1234567890; uno por nombre, con t.me/nombre."""
    c = str(canal or "").strip()
    if c.startswith("-100") and c[4:].isdigit():
        return f"https://t.me/c/{c[4:]}"
    c = c.removeprefix("@")
    return f"https://t.me/{c}" if c and not c.lstrip("-").isdigit() else None


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("orden", choices=["cargar", "listar"])
    ap.add_argument("fichero", nargs="?")
    args = ap.parse_args(argv)
    con = conectar(config_mod.cargar().db)
    if args.orden == "cargar":
        with open(args.fichero, encoding="utf-8") as f:
            print("guardados:", guardar(con, json.load(f)))
    else:
        for s in por_secciones(con):
            print(f"== {s['titulo']} ({s['n']})")
            for g, lista in s["grupos"]:
                for e in lista:
                    print(f"  [{g or '-'}] {e['nombre']} · {e['url']}")


if __name__ == "__main__":
    main()
