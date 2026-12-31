import importlib

from fastapi.testclient import TestClient

from biblioteca_rpg import revistas_dg


def test_numero_revista():
    assert revistas_dg.numero_revista("Magazines/Strategy and Tactics Magazine/S&T 022 - Renaissance of Infantry.pdf") == ("S", 22)
    assert revistas_dg.numero_revista("Magazines/Strategy and Tactics Magazine/ST250-Web.pdf") == ("S", 250)
    assert revistas_dg.numero_revista("Magazines/Strategy and Tactics Magazine/S&T Book I.pdf") is None
    assert revistas_dg.numero_revista("Magazines/World at war/World at War 08.pdf") == ("W", 8)
    assert revistas_dg.numero_revista("Magazines/Dragon Magazine/Dragon 100.pdf") is None


def test_codigos_oficiales():
    assert revistas_dg.codigos_oficiales("S22_RoI_v10.vmod") == {("S", 22)}
    assert revistas_dg.codigos_oficiales("M15-S315 RedTideCombined.vmod") == {("M", 15), ("S", 315)}
    assert revistas_dg.codigos_oficiales("CIE W97-W98-W99-W100 Scenario Rules v6.pdf") == {
        ("W", 97), ("W", 98), ("W", 99), ("W", 100)}
    assert revistas_dg.codigos_oficiales("W101 Solomons Campaign Rules v4.pdf") == {("W", 101)}
    assert revistas_dg.codigos_oficiales("SPI-Kiev.vmod") == set()
    assert revistas_dg.codigos_oficiales("CIE System Rules v7.pdf") == set()


def test_ficha_cruza_revista_y_material(tmp_path, monkeypatch):
    raiz = tmp_path / "biblio"
    ficheros = {
        "Magazines/Strategy and Tactics Magazine/S&T 250 - Red Dragon Rising.pdf": b"%PDF-1.4",
        "Wargames/Decision Games/_E-Rules oficiales/Strategy & Tactics Rules/S250 Red Dragon Rising Rules.pdf": b"%PDF-1.4",
        "Wargames/Decision Games/_E-Rules oficiales/Strategy & Tactics Rules/ITALIAN/S250 Regole.rtf": b"{\\rtf}",
        "Wargames/Decision Games/_Vassal oficiales/Strategy & Tactics/S250-RedDragonRising.vmod": b"PK",
        "Wargames/Decision Games/_Vassal oficiales/Strategy & Tactics/S251-Cobra.vmod": b"PK",
    }
    for rel, datos in ficheros.items():
        p = raiz / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(datos)
    monkeypatch.setenv("BIBLIOTECA_RAIZ", str(raiz))
    monkeypatch.setenv("BIBLIOTECA_DATOS", str(tmp_path / "datos"))
    from biblioteca_rpg import config, db, indexador
    cfg = config.cargar()
    con = db.conectar(cfg.db)
    indexador.sincronizar(con, cfg, cfg.areas)
    ids = {r["nombre"]: r["id"] for r in con.execute("SELECT id, nombre FROM docs")}
    con.close()
    revistas_dg._cache.clear()
    from biblioteca_rpg import web
    importlib.reload(web)
    cliente = TestClient(web.app)

    html = cliente.get(f"/libro/{ids['S&T 250 - Red Dragon Rising.pdf']}").text
    assert "Material oficial de Decision Games" in html
    assert f"/libro/{ids['S250 Red Dragon Rising Rules.pdf']}" in html
    assert "S250-RedDragonRising.vmod" in html and "S251-Cobra" not in html
    assert "ITALIAN" in html

    html = cliente.get(f"/libro/{ids['S250 Red Dragon Rising Rules.pdf']}").text
    assert f"/libro/{ids['S&T 250 - Red Dragon Rising.pdf']}" in html

    r = cliente.get("/oficial-dg", params={"r": "Wargames/Decision Games/_Vassal oficiales/Strategy & Tactics/S250-RedDragonRising.vmod"})
    assert r.status_code == 200 and r.content == b"PK"
    assert cliente.get("/oficial-dg", params={"r": "Magazines/Strategy and Tactics Magazine/S&T 250 - Red Dragon Rising.pdf"}).status_code == 404
    assert cliente.get("/oficial-dg", params={"r": "Wargames/Decision Games/_Vassal oficiales/../../../Magazines/x.pdf"}).status_code == 404
