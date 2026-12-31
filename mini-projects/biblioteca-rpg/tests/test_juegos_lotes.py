from biblioteca_rpg.juegos_lotes import destino

JUEGOS = {
    "Shadowrun": {"base": "RPG/Shadowrun", "ediciones": ["5e (Catalyst, 2013)", "6e (Catalyst, 2019)"]},
    "Cairn": {"base": "RPG/Cairn", "ediciones": []},
    "Games Workshop/Mordheim": {"base": "Wargames/Games Workshop/Mordheim", "ediciones": []},
}


def r(**k):
    base = {"tipo_juego": "rol", "juego": "Cairn", "en_lista": True, "edicion": "", "editorial": "",
            "tipo": "Adventures", "seguridad": "alta"}
    return {**base, **k}


def test_destino_juego_de_la_lista():
    assert destino(None, r(), JUEGOS, {})[0] == "RPG/Cairn/Adventures"
    assert destino(None, r(juego="Shadowrun", edicion="5e (catalyst, 2013)"), JUEGOS, {})[0] == \
        "RPG/Shadowrun/5e (Catalyst, 2013)/Adventures"
    assert destino(None, r(juego="Shadowrun"), JUEGOS, {})[0] == "RPG/Shadowrun/_Por clasificar"
    assert destino(None, r(juego="Games Workshop/Mordheim", tipo="Core Rules"), JUEGOS, {})[0] == \
        "Wargames/Games Workshop/Mordheim/Rules"
    assert destino(None, r(juego="cairn", en_lista=False), JUEGOS, {})[0] == "RPG/Cairn/Adventures"


def test_destino_dudoso_o_de_ningun_juego_se_queda():
    assert destino(None, r(seguridad="baja"), JUEGOS, {})[0] is None
    assert destino(None, r(tipo_juego="ninguno"), JUEGOS, {})[0] is None
    assert destino(None, r(juego="Inventado", en_lista=False), JUEGOS, {})[0] is None  # sin comprobar


def test_destino_juego_nuevo_comprobado():
    v = {"Scrawl": {"existe": True, "nombre_oficial": "Scrawl: Ultimate Edition", "editorial": "Slloyd14",
                    "tipo_juego": "rol"},
         "Falso": {"existe": False, "nombre_oficial": "", "editorial": "", "tipo_juego": "rol"},
         "Tanques": {"existe": True, "nombre_oficial": "Tanques", "editorial": "", "tipo_juego": "wargame"}}
    assert destino(None, r(juego="Scrawl", en_lista=False, tipo="Core Rules"), JUEGOS, v)[0] == \
        "RPG/Scrawl - Ultimate Edition/Core Rules"
    assert destino(None, r(juego="Falso", en_lista=False), JUEGOS, v)[0] is None
    assert destino(None, r(juego="Tanques", en_lista=False, tipo="Core Rules"), JUEGOS, v)[0] == \
        "Wargames/Other Publishers/Tanques/Rules"


def test_mismo_juego_con_otro_nombre():
    from biblioteca_rpg.juegos_lotes import _nuevos
    juegos = {**JUEGOS, "Basic Fantasy": {"base": "RPG/Basic Fantasy", "ediciones": []}}
    assert destino(None, r(juego="Basic Fantasy RPG", en_lista=False), juegos, {})[0] == "RPG/Basic Fantasy/Adventures"
    v = {"BFRPG": {"existe": True, "nombre_oficial": "Basic Fantasy Role-Playing Game", "editorial": "", "tipo_juego": "rol"}}
    assert destino(None, r(juego="BFRPG", en_lista=False), juegos, v)[0] == "RPG/Basic Fantasy/Adventures"
    resp = {"1": r(juego="Basic Fantasy RPG", en_lista=False), "2": r(juego="", en_lista=False),
            "3": r(juego="Nuevo", en_lista=False)}
    assert list(_nuevos(resp, juegos)) == ["Nuevo"]


def test_alias_de_dnd():
    juegos = {**JUEGOS, "D&D": {"base": "RPG/D&D", "ediciones": ["5e (Wizards of the Coast, 2014)"]}}
    assert destino(None, r(juego="Dungeons & Dragons", edicion="5e (Wizards of the Coast, 2014)"), juegos, {})[0] == \
        "RPG/D&D/5e (Wizards of the Coast, 2014)/Adventures"


def test_dice_que_esta_en_la_lista_pero_no():
    juegos = {**JUEGOS, "Games Workshop/Warhammer 40K": {"base": "Wargames/Games Workshop/Warhammer 40K", "ediciones": []}}
    assert destino(None, r(juego="Warhammer 40,000", tipo_juego="wargame", tipo="Rules"), juegos, {})[0] == \
        "Wargames/Games Workshop/Warhammer 40K/Rules"
    assert destino(None, r(juego="Ravenloft"), {**juegos, "D&D": {"base": "RPG/D&D", "ediciones": []}}, {})[0] == \
        "RPG/D&D/Adventures"
    # Un juego «de la lista» que no está: como nuevo, solo si la web dice que existe.
    assert destino(None, r(juego="Pike & Shotte"), juegos, {})[0] is None
    v = {"Pike & Shotte": {"existe": True, "nombre_oficial": "Pike & Shotte", "editorial": "Warlord Games",
                           "tipo_juego": "wargame"}}
    assert destino(None, r(juego="Pike & Shotte", tipo="Rules"), juegos, v)[0] == "Wargames/Warlord Games/Pike & Shotte/Rules"


def test_editorial_y_nombre_sin_aclaraciones():
    v = {"Hardwar": {"existe": True, "nombre_oficial": "Hardwar (2nd edition)", "tipo_juego": "wargame",
                     "editorial": "Strato Minis Studio (original; adquirida por Modiphius en 2024)"},
         "Cosa": {"existe": True, "nombre_oficial": "Cosa", "tipo_juego": "wargame", "editorial": "LPS, Inc"}}
    assert destino(None, r(juego="Hardwar", en_lista=False, tipo="Rules"), JUEGOS, v)[0] == \
        "Wargames/Strato Minis Studio/Hardwar/Rules"
    assert destino(None, r(juego="Cosa", en_lista=False, tipo="Rules"), JUEGOS, v)[0] == "Wargames/LPS/Cosa/Rules"


def test_suplemento_de_un_juego_que_tenemos():
    juegos = {**JUEGOS,
              "D&D": {"base": "RPG/D&D", "ediciones": ["5e (Wizards of the Coast, 2014)", "5e (Wizards of the Coast, 2024)"]},
              "D&D 3rd Party": {"base": "RPG/D&D 3rd Party", "ediciones": ["3e-3.5e", "5e (2014)"]}}
    v = {"Erevan's Guide": {"existe": False, "suplemento_de": "Dungeons & Dragons 5th Edition", "editorial": "Rexx",
                            "nombre_oficial": "", "tipo_juego": "rol"},
         "Oficial": {"existe": False, "suplemento_de": "D&D", "editorial": "Wizards of the Coast",
                     "nombre_oficial": "", "tipo_juego": "rol"},
         "Deep": {"existe": False, "suplemento_de": "Cairn", "editorial": "", "nombre_oficial": "", "tipo_juego": "rol"},
         "Raro": {"existe": False, "suplemento_de": "Juego Que No Tenemos", "editorial": "", "nombre_oficial": "",
                  "tipo_juego": "rol"}}
    carpeta, motivo = destino(None, r(juego="Erevan's Guide", en_lista=False, edicion="5e (Wizards of the Coast, 2014)",
                                      tipo="Supplements"), juegos, v)
    assert carpeta == "RPG/D&D 3rd Party/5e (2014)/Supplements" and motivo.startswith("suplemento de D&D 3rd Party")
    assert destino(None, r(juego="Oficial", en_lista=False, edicion="5e (2024)"), juegos, v)[0] == \
        "RPG/D&D/5e (Wizards of the Coast, 2024)/Adventures"
    assert destino(None, r(juego="Deep", en_lista=False), juegos, v)[0] == "RPG/Cairn/Adventures"
    assert destino(None, r(juego="Raro", en_lista=False), juegos, v)[0] is None


def test_nombre_oficial_con_alias():
    juegos = {**JUEGOS, "Warhammer 40K Roleplay": {"base": "RPG/Warhammer 40K Roleplay", "ediciones": []}}
    v = {"W&G 2e": {"existe": True, "nombre_oficial": "Warhammer 40,000: Wrath & Glory", "editorial": "Cubicle 7",
                    "tipo_juego": "rol"}}
    assert destino(None, r(juego="W&G 2e", en_lista=False, tipo="Supplements"), juegos, v)[0] == \
        "RPG/Warhammer 40K Roleplay/Supplements"
