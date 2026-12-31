import pytest

from biblioteca_rpg import textos as T
from biblioteca_rpg.entrada import con_contenido
from biblioteca_rpg.ordenar_ficha import edicion_por_texto


def test_firma():
    f = T.firma("This product is compatible with the Pathfinder Roleplaying Game. Open Game License v1.0a "
                "Copyright 2014, Rogue Genius Games. All rights reserved.")
    assert f["compat"] == ["Pathfinder 1e"] and f["licencia"][0] == "OGL"
    assert f["copyright"] == {"anio": 2014, "titular": "Rogue Genius Games"}
    f = T.firma("A Fifth Edition compatible adventure for 4-6 characters. System Reference Document 5.1 "
                "is licensed under the Creative Commons Attribution 4.0")
    assert f["compat"] == ["D&D 5e"] and "Creative Commons" in f["licencia"]
    # Un juego OSR que solo cita la licencia del SRD 5.1 no es «compatible con D&D 5e».
    assert T.firma("This work includes material from the System Reference Document 5.1 under the Creative Commons "
                   "license.")["compat"] == []
    assert T.firma("Requires the Pathfinder Second Edition Core Rulebook. ORC License")["compat"] == ["Pathfinder 2e"]
    # Nombrar un juego de pasada no lo hace compatible; «fifth edition» de otro juego tampoco.
    assert T.firma("Our heroes read Call of Cthulhu fifth edition at the table.")["compat"] == []
    assert T.firma("Powered by the Apocalypse. Thanks to Vincent Baker.")["compat"] == ["Powered by the Apocalypse"]
    assert T.firma("")["copyright"] is None


def test_del_copyright():
    conocidas = {"roguegenius": "Rogue Genius Games", "kobold": "Kobold Press"}
    # El del propio libro va delante; la sección 15 de la OGL nombra a Wizards y a otros.
    f = T.firma("Credits. © 2015 Kobold Press. All rights reserved. OPEN GAME LICENSE Version 1.0a ... "
                "System Reference Document Copyright 2000, Wizards of the Coast. Tome of Horrors Copyright 2002, "
                "Necromancer Games.")
    assert T.del_copyright(f, "RPG/D&D 3rd Party/5e (2014)/Adventures/x.pdf", conocidas) == {
        "anio": 2015, "editorial": "Kobold Press"}
    # Sin copyright propio delante: el último de la sección 15 (el del libro).
    f = T.firma("Open Game License Version 1.0a. Copyright 2000, Wizards of the Coast. Pathfinder Core Rulebook "
                "© 2009, Paizo Publishing. Guns of the Sea © 2014, Rogue Genius Games.")
    assert T.del_copyright(f, "RPG/Pathfinder 3rd Party/1e (2009)/x.pdf", conocidas) == {
        "anio": 2014, "editorial": "Rogue Genius Games"}
    # Un autor que no es editorial conocida da el año, pero no la editorial.
    assert T.del_copyright(T.firma("© 2019 Michael Martin. All rights reserved."), "RPG/x.pdf", conocidas) == {
        "anio": 2019}
    # Wizards solo vale en sus propias líneas.
    f = T.firma("Copyright 2000, Wizards of the Coast. All rights reserved.")
    assert T.del_copyright(f, "RPG/D&D 3rd Party/3e-3.5e/x.pdf", conocidas) == {}
    assert T.del_copyright(f, "RPG/D&D/3e (Wizards of the Coast, 2000)/x.pdf", {"wizardsofcoast": "Wizards of the Coast"}) == {
        "anio": 2000, "editorial": "Wizards of the Coast"}


def test_es_aventura():
    assert T.es_aventura("An adventure for four to six characters of 3rd level. Read-aloud text is in boxes.")
    assert T.es_aventura("A 5e adventure for 4-6 characters, optimized for 5th-level PCs.")
    # Una sola pista (un suplemento que sugiere un uso) no basta.
    assert not T.es_aventura("New spells and feats. Use them in an adventure for your players.")
    assert T.firma("")["aventura"] is False


def test_huella():
    texto = "PORTADA " * 60 + "El texto del libro, el mismo en las dos copias. " * 80
    assert T.huella(texto) and T.huella(texto) == T.huella(texto.replace("PORTADA", "portada"))
    assert T.huella(texto) != T.huella(texto.replace("mismo", "otro"))
    assert T.huella("corto") is None


@pytest.fixture()
def con(tmp_path, monkeypatch):
    monkeypatch.setenv("BIBLIOTECA_RAIZ", str(tmp_path / "biblio"))
    monkeypatch.setenv("BIBLIOTECA_DATOS", str(tmp_path / "datos"))
    (tmp_path / "biblio").mkdir()
    from biblioteca_rpg import config, db
    c = db.conectar(config.cargar().db)
    textos = {
        1: ("RPG/Traveller/Core Rules", "Jump drive starship Imperium Zhodani Vargr Aslan subsector astrogation " * 60),
        2: ("RPG/Traveller/Supplements", "Zhodani psionics Vargr corsairs subsector Imperium starship " * 20),
        3: ("RPG/Cairn/Adventures", "Woodland fae hollow knight bramble druid moss " * 20),
        4: ("RPG/Traveller/Core Rules", "Jump drive starship Imperium Zhodani Vargr Aslan subsector astrogation " * 60),
    }
    with c:
        for i, (carpeta, _) in textos.items():
            c.execute("INSERT INTO docs (id, ruta, carpeta, nombre, titulo) VALUES (?, ?, ?, ?, ?)",
                      (i, f"{carpeta}/libro{i}.pdf", carpeta, f"libro{i}.pdf", f"Libro {i}"))
    for i, (_, texto) in textos.items():
        T.guardar(c, i, texto)
    return c


def test_parecidos_mismo_texto_y_voto(con):
    assert [p["doc_id"] for p in T.parecidos(con, 1)][:2] in ([4, 2], [2, 4])
    assert 3 not in [p["doc_id"] for p in T.parecidos(con, 1)]
    assert T.mismo_texto(con, 1) == [4]
    voto = T.votar_carpeta(con, "Zhodani Vargr Imperium subsector starship Aslan astrogation " * 30)
    assert voto["propuesta"].startswith("RPG/Traveller/")
    # Volver a guardar no duplica el índice de texto.
    T.guardar(con, 3, "Woodland fae hollow knight bramble druid moss " * 20)
    assert con.execute("SELECT COUNT(*) FROM textos_fts WHERE textos_fts MATCH 'bramble'").fetchone()[0] == 1
    # Al quitar el libro del catálogo se va su texto.
    with con:
        con.execute("DELETE FROM docs WHERE id=3")
    assert con.execute("SELECT COUNT(*) FROM textos_fts WHERE textos_fts MATCH 'bramble'").fetchone()[0] == 0


def test_edicion_por_texto():
    eds = ["0e - OD&D (TSR, 1974)", "3e-3.5e (Wizards of the Coast, 2000)", "5e (Wizards of the Coast, 2014)",
           "5e (Wizards of the Coast, 2024)"]
    assert edicion_por_texto("RPG/D&D", eds, "D&D 5e") == "5e (Wizards of the Coast, 2014)"
    assert edicion_por_texto("RPG/D&D", eds, "D&D 5e (2024)") == "5e (Wizards of the Coast, 2024)"
    assert edicion_por_texto("RPG/D&D", eds, "D&D 3.5e") == "3e-3.5e (Wizards of the Coast, 2000)"
    assert edicion_por_texto("RPG/D&D", eds, "Pathfinder 1e") is None  # de otro juego
    assert edicion_por_texto("RPG/Pathfinder", ["1e (Paizo, 2009)", "2e (Paizo, 2019)", "2e - Remaster (Paizo, 2023)"],
                             "Pathfinder 2e") == "2e (Paizo, 2019)"


def test_con_contenido():
    p = {"propuesta": "RPG/A", "confianza": 0.5, "apoyos": 3, "alternativas": [["RPG/A", 50], ["RPG/B", 30]]}
    assert con_contenido(p, {"propuesta": "RPG/A", "confianza": 0.8})["confianza"] == 0.7
    assert con_contenido(p, {"propuesta": "RPG/C", "confianza": 0.6})["alternativas"][-1] == ["RPG/C", 60]
    assert con_contenido(p, {"propuesta": "RPG/C", "confianza": 0.6})["propuesta"] == "RPG/A"
    vacio = {"propuesta": None, "confianza": 0.0, "apoyos": 0, "alternativas": []}
    assert con_contenido(vacio, {"propuesta": "RPG/C", "confianza": 0.9, "alternativas": []})["confianza"] == 0.55
