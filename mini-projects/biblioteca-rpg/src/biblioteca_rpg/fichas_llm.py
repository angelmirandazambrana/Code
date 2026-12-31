"""Fichas de RPGGeek dudosas, decididas por Claude Haiku en vez de a mano.

    python -m biblioteca_rpg.fichas_llm probar [--n 50]        # con lo que ya decidiste a mano: ¿acierta?
    python -m biblioteca_rpg.fichas_llm revisar [--maximo N] [--ensayo]

Para cada libro con una ficha dudosa, Haiku ve lo que se sabe del PDF (nombre, carpeta, sistema, editorial,
año, título interno y el principio del texto) y los candidatos de RPGGeek, y dice cuál es o que ninguno.
Solo se aplica lo que dice con seguridad alta: «es este» acepta la ficha y «ninguno» la descarta. Lo demás
sigue en «Por decidir», con la opinión de Haiku guardada. Respeta LLM_MAX_DOLARES_MES.
"""

import argparse
import json
import os
import random
import re
import sys
import time

from . import config as config_mod
from .db import conectar
from .enriquecer import aplicar
from .llm import ESQUEMA_USO, MODELOS, PRECIOS, gastado_este_mes, texto_inicio

MODELO = MODELOS["haiku"]
# Accesorios de una aventura: Haiku los confunde con la aventura, así que su «es este» no se aplica solo.
RE_ACCESORIO = re.compile(r"interactive maps?|\bmaps?\b|poster|\bcards?\b|character sheets?|pawns?|handouts?", re.I)
NOTA = "Haiku"
ESQUEMA = {
    "type": "object", "additionalProperties": False, "required": ["eleccion", "seguridad", "motivo"],
    "properties": {
        "eleccion": {"type": "integer", "description": "número del candidato que es este libro; 0 si ninguno"},
        "seguridad": {"type": "string", "enum": ["alta", "media", "baja"]},
        "motivo": {"type": "string"},
    },
}
SISTEMA = """Emparejas PDFs de una biblioteca de rol y wargames con su ficha de RPGGeek/BoardGameGeek.
Te doy lo que se sabe del PDF y unos candidatos. Di qué candidato es exactamente este libro (el mismo producto:
mismo título, aunque cambie el formato o la edición impresa) o 0 si ninguno lo es. Un suplemento NO es el
manual básico de su juego; un número de revista no es otro número; una aventura no es la línea entera del
juego. Los mapas (también «Interactive Maps»), cartas, pósteres u hojas de personaje de una aventura NO son la
aventura: solo valen si el candidato es ese mismo accesorio. Seguridad «alta» solo si no hay duda razonable. Responde en español, con un motivo corto."""


def limite_mes() -> float:
    return float(os.environ.get("LLM_MAX_DOLARES_MES") or 10)


def _candidatos(datos: dict) -> list[dict]:
    """Los candidatos en el orden guardado, con la ficha completa del elegido donde toque."""
    elegido = datos.get("elegido") or {}
    lista = [dict(c) for c in datos.get("candidatos") or []]
    for i, c in enumerate(lista):
        if c.get("id") == elegido.get("id"):
            lista[i] = {**c, **elegido}
    if elegido.get("id") and not any(c.get("id") == elegido["id"] for c in lista):
        lista.insert(0, elegido)
    return lista[:6]


def _describe_candidato(i: int, c: dict) -> str:
    partes = [f"{i}. «{c.get('nombre', '')}»"]
    if c.get("anio"):
        partes.append(f"año {c['anio']}")
    if c.get("editoriales"):
        partes.append("editorial " + ", ".join(c["editoriales"][:3]))
    if c.get("sistema"):
        partes.append("sistema " + ", ".join(c["sistema"][:2]))
    if c.get("serie"):
        partes.append("serie " + ", ".join(c["serie"][:2]))
    if c.get("alternativos"):
        partes.append("otros nombres: " + "; ".join(c["alternativos"][:4]))
    return " · ".join(partes)


def peticion(doc: dict, candidatos: list[dict], texto: str = "") -> str:
    campos = [("Fichero", doc.get("nombre")), ("Carpeta", doc.get("carpeta")), ("Sistema", doc.get("sistema")),
              ("Edición", doc.get("edicion")), ("Editorial", doc.get("editorial") or doc.get("ext_editorial")),
              ("Año", doc.get("publicado") or doc.get("anio")), ("Páginas", doc.get("paginas")),
              ("Título interno del PDF", doc.get("pdf_titulo")), ("Autor interno", doc.get("pdf_autor")),
              ("ISBN", doc.get("isbn"))]
    pdf = "\n".join(f"{k}: {v}" for k, v in campos if v)
    if texto:
        pdf += f"\nPrincipio del texto:\n{texto[:1500]}"
    cands = "\n".join(_describe_candidato(i, c) for i, c in enumerate(candidatos, 1))
    return f"PDF:\n{pdf}\n\nCandidatos de RPGGeek:\n{cands}\n\n¿Cuál es? (0 = ninguno)"


def preguntar(cliente, doc: dict, candidatos: list[dict], texto: str = "") -> tuple[dict, float]:
    r = cliente.messages.create(
        model=MODELO, max_tokens=1500, system=SISTEMA,
        messages=[{"role": "user", "content": peticion(doc, candidatos, texto)}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": ESQUEMA}},
    )
    pe, ps = PRECIOS[MODELO]
    coste = r.usage.input_tokens / 1e6 * pe + r.usage.output_tokens / 1e6 * ps
    texto_r = next((b.text for b in r.content if b.type == "text"), "{}")
    try:
        res = json.loads(texto_r)
    except json.JSONDecodeError:
        return {"eleccion": -1, "seguridad": "baja", "motivo": "respuesta ilegible"}, coste
    if not 0 <= int(res.get("eleccion", -1)) <= len(candidatos):
        res["eleccion"], res["seguridad"] = -1, "baja"
    return res, coste


def _filas(con, estados: tuple, n: int | None, al_azar: bool = False, con_motivos: bool = False) -> list:
    """con_motivos: solo las que se guardaron con el porqué de la duda (las decididas a mano antes no lo tienen)."""
    marcas = ",".join("?" * len(estados))
    filtro = " AND e.datos LIKE '%\"motivos\"%'" if con_motivos else ""
    filas = con.execute(
        f"SELECT e.doc_id, e.estado, e.ref, e.datos, d.* FROM extra e JOIN docs d ON d.id = e.doc_id "
        f"WHERE e.fuente='geek' AND e.estado IN ({marcas}){filtro} ORDER BY e.doc_id",
        estados).fetchall()
    if al_azar:
        filas = random.Random(1).sample(filas, min(n or len(filas), len(filas)))
    return filas[:n] if n else filas


def _texto(cfg, ruta: str) -> str:
    try:
        return texto_inicio(cfg.raiz / ruta)
    except Exception:  # PDF roto o no es PDF: sin texto
        return ""


def _apuntar_gasto(con, dolares: float, etiqueta: str) -> None:
    con.executescript(ESQUEMA_USO)
    with con:
        con.execute("INSERT INTO llm_uso (fecha, modelo, entrada_id, tokens_entrada, tokens_salida, dolares) "
                    "VALUES (?, ?, NULL, NULL, NULL, ?)", (int(time.time()), f"{MODELO} ({etiqueta})", dolares))


def probar(con, cfg, n: int = 50) -> dict:
    """Con fichas que ya decidiste a mano (y que tenían dudas): ¿dice Haiku lo mismo? No cambia nada."""
    import anthropic
    cliente = anthropic.Anthropic()
    cuenta = {"probadas": 0, "alta": 0, "aciertos_alta": 0, "aciertos_todas": 0, "gasto": 0.0}
    for f in _filas(con, ("aceptado", "rechazado"), n, al_azar=True, con_motivos=True):
        datos = json.loads(f["datos"])
        cands = _candidatos(datos)
        if not cands:
            continue
        res, coste = preguntar(cliente, dict(f), cands, _texto(cfg, f["ruta"]))
        cuenta["gasto"] += coste
        correcto = 0 if f["estado"] == "rechazado" else next(
            (i for i, c in enumerate(cands, 1) if str(c.get("id")) == str(f["ref"])), None)
        acierta = res["eleccion"] == correcto
        cuenta["probadas"] += 1
        cuenta["aciertos_todas"] += acierta
        if res["seguridad"] == "alta":
            cuenta["alta"] += 1
            cuenta["aciertos_alta"] += acierta
        marca = "✓" if acierta else "✗"
        print(f"  {marca} {res['seguridad']:5} Haiku {res['eleccion']} / tú {correcto}  {f['nombre'][:60]}"
              f"  — {res.get('motivo', '')[:90]}", flush=True)
    _apuntar_gasto(con, cuenta["gasto"], "fichas, prueba")
    cuenta["gasto"] = round(cuenta["gasto"], 3)
    return cuenta


def revisar(con, cfg, maximo: int | None = None, ensayo: bool = False) -> dict:
    """Las fichas pendientes: lo que Haiku ve claro se acepta o se descarta; lo demás sigue esperando."""
    import anthropic
    cliente = anthropic.Anthropic()
    cuenta = {"revisadas": 0, "aceptadas": 0, "descartadas": 0, "siguen": 0, "gasto": 0.0}
    cambiados = []
    for f in _filas(con, ("pendiente",), None):
        if maximo is not None and cuenta["revisadas"] >= maximo:
            break
        datos = json.loads(f["datos"])
        if (datos.get("haiku") or {}).get("eleccion") is not None:
            continue  # ya lo vio y no lo tuvo claro
        if gastado_este_mes(con) + cuenta["gasto"] >= limite_mes():
            print("Tope de gasto del mes alcanzado", file=sys.stderr)
            break
        cands = _candidatos(datos)
        if not cands:
            continue
        res, coste = preguntar(cliente, dict(f), cands, _texto(cfg, f["ruta"]))
        cuenta["gasto"] += coste
        cuenta["revisadas"] += 1
        datos["haiku"] = {**res, "fecha": int(time.time())}
        estado, ref = "pendiente", f["ref"]
        if res["seguridad"] == "alta" and res["eleccion"] > 0 and not RE_ACCESORIO.search(f["nombre"]):
            elegido = cands[res["eleccion"] - 1]
            datos["elegido"] = {**elegido, "tipo": elegido.get("tipo") or datos.get("tipo"),
                                "autores": elegido.get("autores") or []}
            estado, ref = "auto", str(elegido.get("id"))
            cuenta["aceptadas"] += 1
        elif res["seguridad"] == "alta" and res["eleccion"] == 0:
            estado, ref = "sin_resultado", None
            cuenta["descartadas"] += 1
        else:
            cuenta["siguen"] += 1
        if ensayo:
            print(f"  {estado:13} {res['eleccion']} {res['seguridad']:5} {f['nombre'][:60]} — {res.get('motivo', '')[:80]}")
            continue
        with con:
            con.execute("UPDATE extra SET estado=?, ref=?, datos=?, decidido_en=? WHERE doc_id=? AND fuente='geek'",
                        (estado, ref, json.dumps(datos, ensure_ascii=False), int(time.time()), f["doc_id"]))
        if estado != "pendiente":
            cambiados.append(f["doc_id"])
        if cuenta["revisadas"] % 50 == 0:
            print(f"  {cuenta['revisadas']} revisadas ({cuenta['gasto']:.2f} $)", flush=True)
    if not ensayo:
        aplicar(con, cambiados)
    _apuntar_gasto(con, cuenta["gasto"], "fichas")
    cuenta["gasto"] = round(cuenta["gasto"], 3)
    return cuenta


POR_DIA = 1500
_HECHO: dict = {}


def automatico(con, cfg) -> None:
    """Desde el bucle del clasificador, una vez al día: las fichas dudosas nuevas (y las que no cupieron en el
    tope del mes) se las pasa a Haiku. Sin ANTHROPIC_API_KEY o con el tope gastado, no hace nada."""
    hoy = time.strftime("%Y-%m-%d")
    if _HECHO.get("dia") == hoy or not os.environ.get("ANTHROPIC_API_KEY"):
        return
    _HECHO["dia"] = hoy
    if gastado_este_mes(con) >= limite_mes():
        return
    try:
        c = revisar(con, cfg, POR_DIA)
        if c["revisadas"]:
            print(f"Fichas de RPGGeek (Haiku): {c}", flush=True)
    except Exception as ex:  # que un fallo de la API no pare el clasificador
        print(f"Fichas de RPGGeek (Haiku): {ex}", flush=True)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("orden", choices=["probar", "revisar"])
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--maximo", type=int)
    ap.add_argument("--ensayo", action="store_true")
    args = ap.parse_args(argv)
    cfg = config_mod.cargar()
    con = conectar(cfg.db)
    if args.orden == "probar":
        print(probar(con, cfg, args.n))
    else:
        print(revisar(con, cfg, args.maximo, args.ensayo))


if __name__ == "__main__":
    main()
