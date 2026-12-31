from biblioteca_rpg import ordenar_ficha as O

JUEGOS = {"Cairn": {"base": "RPG/Cairn", "ediciones": []},
          "Shadowrun": {"base": "RPG/Shadowrun", "ediciones": ["5e (Catalyst, 2013)"]},
          "Mordheim": {"base": "Wargames/GW/Mordheim", "ediciones": []}}


def test_tipo_de_ficha():
    assert O.tipo_de_ficha({"genero": ["Fantasy", "Scenario / Adventure / Module"]}) == "Adventures"
    assert O.tipo_de_ficha({"genero": ["Sourcebook (rules/options to enhance play)",
                                       "Campaign Setting (game world)"]}) is None  # dos tipos: no se sabe
    assert O.tipo_de_ficha({"genero": ["Horror"]}) is None


def test_madre_valida():
    assert O.madre_valida("RPG/Cairn", JUEGOS)
    assert O.madre_valida("RPG/Shadowrun/5e (Catalyst, 2013)", JUEGOS)
    assert not O.madre_valida("RPG/Shadowrun", JUEGOS)  # tiene ediciones y no se sabe cuál
    assert not O.madre_valida("Wargames/GW/Mordheim", JUEGOS)
    assert not O.madre_valida("RPG/Otro", JUEGOS)
