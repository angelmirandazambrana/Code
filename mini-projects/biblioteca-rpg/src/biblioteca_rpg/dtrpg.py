"""DriveThruRPG como fuente de la biblioteca, igual que Telegram.

    python -m biblioteca_rpg.dtrpg importar RUTA/library.dat   # lo que ya bajó la app de escritorio
    python -m biblioteca_rpg.dtrpg sincronizar [--ensayo]      # baja a _Inbox lo nuevo de tu biblioteca
    python -m biblioteca_rpg.dtrpg vigilar                     # sincroniza cada DTRPG_CADA_HORAS
    python -m biblioteca_rpg.dtrpg migrar-residuo [--ejecutar] # RPG/DrivethroughRPG -> _Inbox/_DriveThruRPG
    python -m biblioteca_rpg.dtrpg estado

Qué hace:
- Guarda en la tabla dtrpg_ficheros cada fichero de tu biblioteca de DriveThruRPG con su título,
  editorial y sistema oficiales. El clasificador (entrada_lotes) los usa como pista para Haiku.
- Las descargas (de este módulo o de la app de escritorio) caen en _Inbox/_DriveThruRPG/<Editorial>/<Producto>.
  `recoger` (lo llama el clasificador en cada pasada) sube cada producto ya terminado a _Inbox/<Producto>,
  donde entra en la Entrada como cualquier otra llegada.
- Nunca vuelve a bajar lo que ya está apuntado (bajado por la app, por aquí o ya en la biblioteca), aunque
  el clasificador lo haya movido de sitio: la tabla manda, no la existencia del fichero.

La API es la NO documentada que usan la app oficial y el proyecto drpg (github.com/glujan/drpg): solo
sirve para tu propia biblioteca. Hace falta la clave de aplicación de tu cuenta en DTRPG_API_KEY (.env).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import time
from pathlib import Path

from . import config as config_mod
from .db import conectar

CARPETA = "_DriveThruRPG"          # dentro de la entrada; el «_» hace que escanear no la coja entera
RESIDUO = "RPG/DrivethroughRPG"    # donde descargaba antes la app de escritorio
API_URL = "https://api.drivethrurpg.com/api/vBeta/"
NOMBRE_MIN = 12                    # nombres más cortos («Map.pdf») no bastan para decir «ya lo tengo»
HECHOS = ("app", "descargado", "ya_en_biblioteca")

ESQUEMA = """
-- estado: app (lo bajó la app de escritorio), descargado, ya_en_biblioteca, error
CREATE TABLE IF NOT EXISTS dtrpg_ficheros (
    order_product_id INTEGER NOT NULL,
    indice INTEGER NOT NULL,
    product_id TEXT,
    titulo TEXT, editorial TEXT, sistema TEXT,
    nombre TEXT NOT NULL,
    md5 TEXT,
    tamano INTEGER,
    estado TEXT NOT NULL,
    archivo TEXT,                       -- ruta (relativa a la raíz) donde quedó al llegar
    nota TEXT,
    procesado_en INTEGER,
    PRIMARY KEY (order_product_id, indice)
);
CREATE INDEX IF NOT EXISTS ix_dtrpg_nombre ON dtrpg_ficheros(nombre COLLATE NOCASE);
"""


def preparar(con) -> None:
    con.executescript(ESQUEMA)


# --- library.dat (Qt «binary JSON», formato qbjs de Qt 5) ---------------------------------------

def _qstr(d: bytes, pos: int, latin: bool) -> str:
    if latin:
        n = struct.unpack_from("<H", d, pos)[0]
        return d[pos + 2:pos + 2 + n].decode("latin1")
    n = struct.unpack_from("<I", d, pos)[0]
    return d[pos + 4:pos + 4 + 2 * n].decode("utf-16-le")


def _qvalor(d: bytes, base: int, v: int):
    tipo, latin_o_int, valor = v & 7, (v >> 3) & 1, v >> 5
    if tipo == 1:
        return bool(valor)
    if tipo == 2:
        if latin_o_int:
            return valor - (1 << 27) if valor & (1 << 26) else valor
        return struct.unpack_from("<d", d, base + valor)[0]
    if tipo == 3:
        return _qstr(d, base + valor, bool(latin_o_int))
    if tipo in (4, 5):
        return _qbase(d, base + valor)
    return None


def _qbase(d: bytes, b: int):
    _tam, cab, tabla = struct.unpack_from("<III", d, b)
    largo = cab >> 1
    if cab & 1:
        res = {}
        for i in range(largo):
            e = b + struct.unpack_from("<I", d, b + tabla + 4 * i)[0]
            v = struct.unpack_from("<I", d, e)[0]
            res[_qstr(d, e + 4, bool((v >> 4) & 1))] = _qvalor(d, b, v)
        return res
    return [_qvalor(d, b, struct.unpack_from("<I", d, b + tabla + 4 * i)[0]) for i in range(largo)]


def leer_library_dat(ruta: Path) -> list[dict]:
    d = Path(ruta).read_bytes()
    if d[:4] != b"qbjs":
        raise ValueError(f"{ruta} no es un library.dat de la app de DriveThruRPG")
    datos = _qbase(d, 8)
    return datos if isinstance(datos, list) else list(datos.values())


def importar_app(con, productos: list[dict]) -> int:
    """Apunta lo que bajó la app de escritorio (para no volver a bajarlo y como pista)."""
    preparar(con)
    n = 0
    ahora = int(time.time())
    with con:
        for p in productos:
            for i, f in enumerate(p.get("files") or []):
                nombre = f.get("localFileName") or f.get("serverFileName")
                if not nombre or not p.get("orderProductId"):
                    continue
                bajado = f.get("status") == 2 and bool(f.get("localFileName"))
                con.execute(
                    "INSERT INTO dtrpg_ficheros (order_product_id, indice, product_id, titulo, editorial, sistema,"
                    " nombre, md5, tamano, estado, procesado_en) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(order_product_id, indice) DO UPDATE SET product_id=excluded.product_id,"
                    " titulo=excluded.titulo, editorial=excluded.editorial, sistema=excluded.sistema,"
                    " nombre=excluded.nombre, md5=excluded.md5, tamano=excluded.tamano,"
                    " estado=CASE WHEN dtrpg_ficheros.estado IN ('descargado','ya_en_biblioteca')"
                    "             THEN dtrpg_ficheros.estado ELSE excluded.estado END",
                    (int(p["orderProductId"]), i, str(p.get("productId") or ""), p.get("title"), p.get("publisher"),
                     " > ".join(p.get("ruleSystemTree") or []) or p.get("ruleSystem"), nombre,
                     f.get("localFileHash") or None, f.get("totalSize"),
                     "app" if bajado else "pendiente", ahora))
                n += 1
    return n


# --- Pista para el clasificador -----------------------------------------------------------------

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def pista(con, ruta: Path) -> list[str]:
    """Líneas para la petición a Haiku: qué producto de DriveThruRPG es (si lo sabemos)."""
    try:
        nombres = [ruta.name] if ruta.is_file() else [p.name for p in ruta.rglob("*") if p.is_file()][:40]
        filas = []
        for nombre in nombres:
            filas += con.execute("SELECT titulo, editorial, sistema FROM dtrpg_ficheros WHERE nombre = ? "
                                 "COLLATE NOCASE AND titulo IS NOT NULL LIMIT 3", (nombre,)).fetchall()
    except Exception:  # sin tabla todavía, o la ruta ya no está
        return []
    vistos, lineas = set(), []
    for t, e, s in filas:
        if (t, e) in vistos:
            continue
        vistos.add((t, e))
        sistema = f" (sistema en la tienda: {s})" if s and s.lower() not in ("other systems", "0:other systems") else ""
        lineas.append(f"Producto de DriveThruRPG: «{t}», editorial {e}{sistema}")
    return lineas[:3]


# --- Recoger lo descargado ----------------------------------------------------------------------

def recoger(con, cfg, log, estable_seg: int | None = None) -> int:
    """_Inbox/_DriveThruRPG/<Editorial>/<Producto> -> _Inbox/<Producto> cuando ya no cambia."""
    from .entrada import ESTABLE_SEG, _libre, _rel, _ultimo_cambio
    estable = ESTABLE_SEG if estable_seg is None else estable_seg
    base = cfg.raiz / cfg.entrada / CARPETA
    if not base.is_dir():
        return 0
    preparar(con)
    ahora, n = time.time(), 0
    for editorial in sorted(p for p in base.iterdir() if p.is_dir()):
        for producto in sorted(editorial.iterdir()):
            if producto.name.startswith(".") or any(x.name.startswith(".descargando-") for x in producto.rglob("*")):
                continue
            try:
                if ahora - _ultimo_cambio(producto) < estable:
                    continue
            except OSError:
                continue
            destino = _libre(cfg.raiz / cfg.entrada / producto.name)
            shutil.move(str(producto), str(destino))
            log("RECOGER_DTRPG", _rel(cfg, producto), _rel(cfg, destino), f"editorial {editorial.name}")
            with con:
                for f in ([destino] if destino.is_file() else destino.rglob("*")):
                    if f.is_file():
                        con.execute("UPDATE dtrpg_ficheros SET archivo=? WHERE nombre=? COLLATE NOCASE "
                                    "AND archivo IS NULL", (_rel(cfg, f), f.name))
            n += 1
        try:
            editorial.rmdir()  # solo si ha quedado vacía
        except OSError:
            pass
    return n


def migrar_residuo(cfg, ejecutar: bool = False) -> list[list[str]]:
    """Lo que la oleada E no supo colocar vuelve a pasar por la entrada (con su pista de DTRPG)."""
    origen = cfg.raiz / RESIDUO
    destino_base = cfg.raiz / cfg.entrada / CARPETA
    filas = []
    if not origen.is_dir():
        return filas
    for editorial in sorted(p for p in origen.iterdir() if p.is_dir()):
        for producto in sorted(editorial.iterdir()):
            destino = destino_base / editorial.name / producto.name
            if destino.exists():
                filas.append(["SALTO", str(producto), str(destino), "ya existe en la entrada"])
                continue
            filas.append(["MOVER", str(producto), str(destino), ""])
            if ejecutar:
                destino.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(producto), str(destino))
        if ejecutar:
            try:
                editorial.rmdir()
            except OSError:
                pass
    registro = cfg.raiz / "_Reorganizacion" / f"dtrpg_residuo_{time.strftime('%Y%m%d-%H%M')}_{'ejecucion' if ejecutar else 'ensayo'}.csv"
    registro.parent.mkdir(parents=True, exist_ok=True)
    with open(registro, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Accion", "Origen", "Destino", "Nota"])
        w.writerows(filas)
    return filas


# --- Descarga desde la API ----------------------------------------------------------------------

def _seguro(parte: str) -> str:
    """Como drpg: sin los caracteres que Windows no admite."""
    import html
    parte = html.unescape(parte or "")
    parte = re.sub(r'[<>:"/\\|?*]', " - ", parte).strip(" -")
    parte = re.sub(r"( - )+", " - ", parte)
    return re.sub(r"\s+", " ", parte).strip()[:150] or "sin nombre"


def _md5_mas_nuevo(item: dict) -> str | None:
    sumas = item.get("checksums") or []
    return max(sumas, key=lambda s: s.get("checksumDate") or "")["checksum"] if sumas else None


class Api:
    def __init__(self, clave: str, cliente=None):
        import httpx
        self._http = cliente or httpx.Client(base_url=API_URL, timeout=60.0, headers={
            "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        self._clave = clave

    def entrar(self) -> None:
        r = self._http.post("auth_key", params={"applicationKey": self._clave})
        if r.status_code == 401:
            raise SystemExit("DriveThruRPG rechaza la clave de aplicación (DTRPG_API_KEY).")
        r.raise_for_status()
        self._http.headers["Authorization"] = r.json()["token"]

    def productos(self, por_pagina: int = 50):
        pagina = 1
        while True:
            r = self._http.get("order_products", params={"getChecksum": 1, "getFilters": 0, "page": pagina,
                                                         "pageSize": por_pagina, "library": 1, "archived": 0})
            r.raise_for_status()
            lote = r.json()
            if not lote:
                return
            yield from lote
            pagina += 1
            time.sleep(0.5)

    def url(self, order_product_id: int, indice: int) -> str:
        params = {"siteId": 10, "index": indice, "getChecksums": 0}
        r = self._http.get(f"order_products/{order_product_id}/prepare", params=params)
        for _ in range(60):
            r.raise_for_status()
            datos = r.json()
            if not str(datos.get("status", "")).startswith("Preparing"):
                return datos["url"]
            time.sleep(2)
            r = self._http.get(f"order_products/{order_product_id}/check", params=params)
        raise TimeoutError("DriveThruRPG no termina de preparar la descarga")

    def bajar(self, url: str, destino: Path) -> str:
        import httpx
        h = hashlib.md5()
        with httpx.stream("GET", url, follow_redirects=True, timeout=120.0,
                          headers={"User-Agent": "Mozilla/5.0"}) as r:
            r.raise_for_status()
            with open(destino, "wb") as f:
                for trozo in r.iter_bytes(1 << 20):
                    f.write(trozo)
                    h.update(trozo)
        return h.hexdigest()


def decidir(con, nombre: str, md5: str | None, order_product_id: int, indice: int) -> tuple[str, str]:
    """('saltar' | 'ya_en_biblioteca' | 'descargar', nota)."""
    fila = con.execute("SELECT estado, md5 FROM dtrpg_ficheros WHERE order_product_id=? AND indice=?",
                       (order_product_id, indice)).fetchone()
    if fila and fila[0] in HECHOS and (not md5 or not fila[1] or fila[1] == md5):
        return "saltar", "ya apuntado"
    if fila and fila[0] in HECHOS:
        return "descargar", "nueva versión"
    # Bajado por la app con otro número de orden (p. ej. una compra repetida): mismo md5.
    if md5 and con.execute("SELECT 1 FROM dtrpg_ficheros WHERE md5=? AND estado IN ('app','descargado') LIMIT 1",
                           (md5,)).fetchone():
        return "ya_en_biblioteca", "mismo md5 ya bajado"
    if len(nombre) >= NOMBRE_MIN:
        doc = con.execute("SELECT ruta FROM docs WHERE nombre = ? COLLATE NOCASE LIMIT 1", (nombre,)).fetchone()
        if doc:
            return "ya_en_biblioteca", f"mismo nombre en {doc[0]}"
        if con.execute("SELECT 1 FROM entrada WHERE nombre = ? COLLATE NOCASE LIMIT 1", (nombre,)).fetchone():
            return "ya_en_biblioteca", "mismo nombre en la Entrada"
    return "descargar", ""


def sincronizar(con, cfg, api: Api, ensayo: bool = False, maximo: int | None = None) -> dict:
    preparar(con)
    api.entrar()
    cuenta = {"saltar": 0, "ya_en_biblioteca": 0, "descargar": 0, "error": 0}
    base = cfg.raiz / cfg.entrada / CARPETA
    bajados = 0
    for p in api.productos():
        opid = int(p["orderProductId"])
        editorial = (p.get("publisher") or {}).get("name") or "Others"
        for item in p.get("files") or []:
            indice, nombre = int(item["index"]), item["filename"]
            md5 = _md5_mas_nuevo(item)
            accion, nota = decidir(con, nombre, md5, opid, indice)
            cuenta[accion] += 1
            if accion == "saltar" or ensayo:
                continue
            fila = (opid, indice, str(p.get("productId") or ""), p.get("name"), editorial, None, nombre, md5)
            if accion == "ya_en_biblioteca" or (maximo is not None and bajados >= maximo):
                if accion == "ya_en_biblioteca":
                    _apuntar(con, fila, "ya_en_biblioteca", None, nota)
                continue
            carpeta = base / _seguro(editorial) / _seguro(p.get("name"))
            carpeta.mkdir(parents=True, exist_ok=True)
            final = carpeta / _seguro(nombre)
            temporal = carpeta / f".descargando-{final.name}"
            try:
                hecho = api.bajar(api.url(opid, indice), temporal)
                if md5 and hecho != md5:
                    raise ValueError(f"md5 distinto ({hecho} != {md5})")
                os.replace(temporal, final)
                _apuntar(con, fila, "descargado", final.relative_to(cfg.raiz).as_posix(), nota, final.stat().st_size)
                bajados += 1
                print(f"  bajado: {editorial} / {p.get('name')} / {nombre}", flush=True)
            except Exception as ex:  # uno que falle no para el resto
                temporal.unlink(missing_ok=True)
                cuenta["error"] += 1
                _apuntar(con, fila, "error", None, str(ex)[:300])
            time.sleep(1)
    return cuenta


def _apuntar(con, fila, estado, archivo, nota, tamano=None) -> None:
    with con:
        con.execute(
            "INSERT INTO dtrpg_ficheros (order_product_id, indice, product_id, titulo, editorial, sistema, nombre, md5,"
            " estado, archivo, nota, tamano, procesado_en) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(order_product_id, indice) DO UPDATE SET estado=excluded.estado, md5=excluded.md5,"
            " archivo=COALESCE(excluded.archivo, dtrpg_ficheros.archivo), nota=excluded.nota,"
            " tamano=COALESCE(excluded.tamano, dtrpg_ficheros.tamano), procesado_en=excluded.procesado_en",
            (*fila, estado, archivo, nota, tamano, int(time.time())))


def ver_estado(con) -> None:
    preparar(con)
    for estado, n in con.execute("SELECT estado, COUNT(*) FROM dtrpg_ficheros GROUP BY estado ORDER BY 2 DESC"):
        print(f"{estado:18} {n}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="DriveThruRPG como fuente de la biblioteca.")
    sub = ap.add_subparsers(dest="orden", required=True)
    s = sub.add_parser("importar")
    s.add_argument("library_dat")
    s = sub.add_parser("sincronizar")
    s.add_argument("--ensayo", action="store_true")
    s.add_argument("--maximo", type=int)
    sub.add_parser("vigilar")
    s = sub.add_parser("migrar-residuo")
    s.add_argument("--ejecutar", action="store_true")
    sub.add_parser("estado")
    args = ap.parse_args(argv)
    cfg = config_mod.cargar()
    con = conectar(cfg.db)
    if args.orden == "importar":
        print(f"Apuntados {importar_app(con, leer_library_dat(Path(args.library_dat)))} ficheros de la app.")
    elif args.orden == "estado":
        ver_estado(con)
    elif args.orden == "migrar-residuo":
        filas = migrar_residuo(cfg, args.ejecutar)
        print(f"{'Movidos' if args.ejecutar else 'Se moverían'}: {sum(f[0] == 'MOVER' for f in filas)} productos.")
    else:
        clave = os.environ.get("DTRPG_API_KEY", "").strip()
        if not clave:
            print("Sin DTRPG_API_KEY: DriveThruRPG en espera.", flush=True)
            while args.orden == "vigilar":
                time.sleep(3600)
            return
        while True:
            try:
                print(json.dumps(sincronizar(con, cfg, Api(clave), getattr(args, "ensayo", False),
                                             getattr(args, "maximo", None))), flush=True)
            except Exception as ex:
                print(f"Error sincronizando DriveThruRPG: {type(ex).__name__}: {ex}", file=sys.stderr, flush=True)
            if args.orden != "vigilar":
                break
            time.sleep(float(os.environ.get("DTRPG_CADA_HORAS", "12")) * 3600)
    con.close()


if __name__ == "__main__":
    main()
