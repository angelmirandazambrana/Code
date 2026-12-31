import hashlib

import pytest

from biblioteca_rpg import dtrpg


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    raiz = tmp_path / "biblio"
    (raiz / "RPG/Ptolus/Settings").mkdir(parents=True)
    (raiz / "RPG/Ptolus/Settings/MalP-Ptolus_PG.pdf").write_bytes(b"%PDF-1.4 ptolus")
    (raiz / "RPG/DrivethroughRPG/Free League/Tales Map").mkdir(parents=True)
    (raiz / "RPG/DrivethroughRPG/Free League/Tales Map/Tales_Map.zip").write_bytes(b"zip")
    (raiz / "_Inbox").mkdir()
    monkeypatch.setenv("BIBLIOTECA_RAIZ", str(raiz))
    monkeypatch.setenv("BIBLIOTECA_DATOS", str(tmp_path / "datos"))
    monkeypatch.setenv("BIBLIOTECA_PROCESOS", "1")
    from biblioteca_rpg import config, db, indexador
    cfg = config.cargar()
    con = db.conectar(cfg.db)
    indexador.sincronizar(con, cfg, cfg.areas)
    return cfg, con, raiz


PRODUCTOS = [{
    "orderProductId": 100, "productId": "11959", "title": "Ptolus: A Player's Guide", "publisher": "Malhavoc Press",
    "ruleSystem": "Other systems", "ruleSystemTree": ["Other systems"],
    "files": [{"localFileName": "MalP-Ptolus_PG.pdf", "localFileHash": "abc", "totalSize": 15, "status": 2}],
}, {
    "orderProductId": 200, "productId": "5", "title": "Tales from the Loop Map", "publisher": "Free League",
    "ruleSystemTree": ["Year Zero Engine"],
    "files": [{"localFileName": "Tales_Map.zip", "localFileHash": "def", "totalSize": 3, "status": 2},
              {"serverFileName": "Nunca_bajado.pdf", "status": 0}],
}]


def test_importar_y_pista(entorno):
    _cfg, con, raiz = entorno
    assert dtrpg.importar_app(con, PRODUCTOS) == 3
    estados = dict(con.execute("SELECT nombre, estado FROM dtrpg_ficheros").fetchall())
    assert estados == {"MalP-Ptolus_PG.pdf": "app", "Tales_Map.zip": "app", "Nunca_bajado.pdf": "pendiente"}
    lineas = dtrpg.pista(con, raiz / "RPG/DrivethroughRPG/Free League/Tales Map")
    assert lineas == [("Producto de DriveThruRPG: «Tales from the Loop Map», editorial Free League "
                      "(sistema en la tienda: Year Zero Engine)")]
    # «Other systems» no aporta nada: no se dice.
    assert "sistema" not in dtrpg.pista(con, raiz / "RPG/Ptolus/Settings/MalP-Ptolus_PG.pdf")[0]
    # Reimportar no pisa un estado ya resuelto.
    con.execute("UPDATE dtrpg_ficheros SET estado='descargado' WHERE nombre='Nunca_bajado.pdf'")
    dtrpg.importar_app(con, PRODUCTOS)
    assert con.execute("SELECT estado FROM dtrpg_ficheros WHERE nombre='Nunca_bajado.pdf'").fetchone()[0] == "descargado"


def test_decidir(entorno):
    _cfg, con, _raiz = entorno
    dtrpg.importar_app(con, PRODUCTOS)
    assert dtrpg.decidir(con, "MalP-Ptolus_PG.pdf", "abc", 100, 0)[0] == "saltar"
    assert dtrpg.decidir(con, "MalP-Ptolus_PG.pdf", "nuevo", 100, 0) == ("descargar", "nueva versión")
    assert dtrpg.decidir(con, "Otro.pdf", "abc", 999, 0)[0] == "ya_en_biblioteca"  # mismo md5
    assert dtrpg.decidir(con, "MalP-Ptolus_PG.pdf", None, 999, 0)[0] == "ya_en_biblioteca"  # mismo nombre
    assert dtrpg.decidir(con, "Map.pdf", None, 999, 1)[0] == "descargar"  # nombre corto: no basta
    assert dtrpg.decidir(con, "Nunca_bajado.pdf", None, 200, 1)[0] == "descargar"


def test_migrar_y_recoger(entorno):
    cfg, con, raiz = entorno
    dtrpg.importar_app(con, PRODUCTOS)
    assert [f[0] for f in dtrpg.migrar_residuo(cfg)] == ["MOVER"]
    assert (raiz / "RPG/DrivethroughRPG/Free League/Tales Map").exists()  # el ensayo no mueve
    dtrpg.migrar_residuo(cfg, ejecutar=True)
    assert (raiz / "_Inbox/_DriveThruRPG/Free League/Tales Map/Tales_Map.zip").exists()
    assert not (raiz / "RPG/DrivethroughRPG/Free League").exists()
    log = []
    assert dtrpg.recoger(con, cfg, lambda *a: log.append(a), estable_seg=-10) == 1
    assert (raiz / "_Inbox/Tales Map/Tales_Map.zip").exists()
    assert not (raiz / "_Inbox/_DriveThruRPG/Free League").exists()
    assert log[0][0] == "RECOGER_DTRPG"
    assert con.execute("SELECT archivo FROM dtrpg_ficheros WHERE nombre='Tales_Map.zip'").fetchone()[0] == \
        "_Inbox/Tales Map/Tales_Map.zip"


def test_recoger_espera_descargas_a_medias(entorno):
    cfg, con, raiz = entorno
    p = raiz / "_Inbox/_DriveThruRPG/Ed/Prod"
    p.mkdir(parents=True)
    (p / ".descargando-x.pdf").write_bytes(b"a")
    assert dtrpg.recoger(con, cfg, lambda *a: None, estable_seg=-10) == 0
    assert dtrpg.recoger(con, cfg, lambda *a: None, estable_seg=10_000) == 0


class ApiFalsa:
    def __init__(self, productos, contenido=b"%PDF nuevo"):
        self._p, self._c, self.bajadas = productos, contenido, 0

    def entrar(self):
        pass

    def productos(self):
        return iter(self._p)

    def url(self, opid, indice):
        return f"https://x/{opid}/{indice}"

    def bajar(self, url, destino):
        self.bajadas += 1
        destino.write_bytes(self._c)
        return hashlib.md5(self._c).hexdigest()


def test_sincronizar(entorno):
    cfg, con, raiz = entorno
    dtrpg.importar_app(con, PRODUCTOS)
    md5 = hashlib.md5(b"%PDF nuevo").hexdigest()
    api = ApiFalsa([
        {"orderProductId": 100, "productId": "11959", "name": "Ptolus", "publisher": {"name": "Malhavoc Press"},
         "files": [{"index": 0, "filename": "MalP-Ptolus_PG.pdf", "checksums": [{"checksum": "abc", "checksumDate": "2021"}]}]},
        {"orderProductId": 300, "productId": "9", "name": "Free: Dungeon?", "publisher": {"name": "Indie Co"},
         "files": [{"index": 0, "filename": "Free_Dungeon_v1.pdf", "checksums": [{"checksum": md5, "checksumDate": "2026"}]}]},
    ])
    assert dtrpg.sincronizar(con, cfg, api, ensayo=True)["descargar"] == 1 and api.bajadas == 0
    cuenta = dtrpg.sincronizar(con, cfg, api)
    assert cuenta == {"saltar": 1, "ya_en_biblioteca": 0, "descargar": 1, "error": 0}
    bajado = raiz / "_Inbox/_DriveThruRPG/Indie Co/Free - Dungeon/Free_Dungeon_v1.pdf"
    assert bajado.read_bytes() == b"%PDF nuevo"
    # La segunda vez no baja nada, aunque el clasificador ya lo haya movido.
    bajado.unlink()
    assert dtrpg.sincronizar(con, cfg, api)["saltar"] == 2 and api.bajadas == 1


def test_sincronizar_md5_malo(entorno):
    cfg, con, raiz = entorno
    api = ApiFalsa([{"orderProductId": 1, "name": "P", "publisher": {"name": "E"},
                     "files": [{"index": 0, "filename": "Producto_largo.pdf",
                                "checksums": [{"checksum": "otro", "checksumDate": "2026"}]}]}])
    assert dtrpg.sincronizar(con, cfg, api)["error"] == 1
    assert not list((raiz / "_Inbox/_DriveThruRPG/E/P").iterdir())
