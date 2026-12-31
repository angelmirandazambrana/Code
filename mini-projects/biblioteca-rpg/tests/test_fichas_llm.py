from biblioteca_rpg import fichas_llm as F


def test_candidatos_con_la_ficha_del_elegido():
    datos = {"elegido": {"id": 2, "nombre": "B", "sistema": ["X"]},
             "candidatos": [{"id": 1, "nombre": "A"}, {"id": 2, "nombre": "B", "puntos": 0.9}]}
    assert F._candidatos(datos) == [{"id": 1, "nombre": "A"}, {"id": 2, "nombre": "B", "puntos": 0.9, "sistema": ["X"]}]
    # Un elegido que no está entre los candidatos va delante.
    assert [c["id"] for c in F._candidatos({"elegido": {"id": 9}, "candidatos": [{"id": 1}]})] == [9, 1]


def test_peticion():
    doc = {"nombre": "SR3 Core.pdf", "carpeta": "RPG/Shadowrun/3e", "sistema": "Shadowrun", "paginas": 336}
    txt = F.peticion(doc, [{"nombre": "Shadowrun (3rd Edition)", "anio": 1998, "editoriales": ["FASA"]}], "SHADOWRUN")
    assert "Fichero: SR3 Core.pdf" in txt and "Páginas: 336" in txt and "Principio del texto:\nSHADOWRUN" in txt
    assert "1. «Shadowrun (3rd Edition)» · año 1998 · editorial FASA" in txt
