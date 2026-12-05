import app as tracker
from conftest import product


def checks(client, pid):
    return client.get(f"/api/products/{pid}/photo-checks").get_json()


def test_new_product_gets_default_photo_list(client, make_product):
    pid = make_product(name="Titan TXP 18V undershelf battery holder")
    L = checks(client, pid)
    assert len(L) == 9
    assert "below the shelf edge" in L[0]["label"]
    assert any("Video" in c["label"] for c in L)
    p = product(client, pid)
    assert (p["photos_total"], p["photos_taken"], p["photos_uploaded"]) == (9, 0, 0)


def test_kind_specific_wording(client, make_product):
    dock = checks(client, make_product(name="Erbauer EXT 18V charger dock"))
    stub = checks(client, make_product(name="Titan TXP 18V tool holder (rail stub)"))
    assert "charger fitted" in dock[0]["label"]
    assert "tool hung" in stub[0]["label"]


def test_tick_edit_add_remove_and_reset(client, make_product):
    pid = make_product(name="Holder")
    L = checks(client, pid)
    # uploading implies taken
    client.put(f"/api/photo-checks/{L[0]['id']}", json={"uploaded": True})
    client.put(f"/api/photo-checks/{L[1]['id']}", json={"taken": True, "label": "Hero in black"})
    client.delete(f"/api/photo-checks/{L[2]['id']}")
    client.post(f"/api/products/{pid}/photo-checks", json={"label": "Two holders side by side"})
    L2 = checks(client, pid)
    assert len(L2) == 9
    assert L2[0]["taken"] == 1 and L2[0]["uploaded"] == 1
    assert L2[1]["label"] == "Hero in black"
    assert L2[-1]["label"] == "Two holders side by side"
    p = product(client, pid)
    assert (p["photos_taken"], p["photos_uploaded"]) == (2, 1)
    assert client.post(f"/api/products/{pid}/photo-checks", json={"label": " "}).status_code == 400
    L3 = client.post(f"/api/products/{pid}/photo-checks/reset").get_json()
    assert len(L3) == 9 and not any(c["taken"] for c in L3)


def test_emptied_list_stays_empty(client, make_product):
    pid = make_product()
    for c in checks(client, pid):
        client.delete(f"/api/photo-checks/{c['id']}")
    assert checks(client, pid) == []


def test_delete_product_removes_its_checklist(client, make_product):
    pid = make_product()
    assert client.delete(f"/api/products/{pid}").status_code == 200
    with tracker.app.app_context():
        assert tracker.rows("SELECT * FROM photo_checks WHERE product_id=?", (pid,)) == []


def test_existing_products_get_a_list_on_upgrade(client):
    with tracker.app.app_context():
        tracker.db().execute("INSERT INTO products(name) VALUES('Old product')")
        tracker.db().commit()
    tracker.init_db()
    pid = next(p["id"] for p in client.get("/api/products").get_json() if p["name"] == "Old product")
    assert product(client, pid)["photos_total"] == 9


def test_seed_products_once_and_skips_existing(client, make_product):
    make_product(name="Erbauer 12V undershelf battery holder")
    tracker.seed_products()
    tracker.seed_products()
    names = [p["name"] for p in client.get("/api/products").get_json()]
    assert len(names) == len(tracker.SEED_PRODUCTS)
    assert names.count("Erbauer 12V undershelf battery holder") == 1
    assert all(p["photos_total"] == 9 for p in client.get("/api/products").get_json())


def test_fits_screwfix_codes(client, make_product):
    pid = make_product(fits_codes="267ry, 52UCW;267RY")
    assert product(client, pid)["fits_codes"] == "267RY, 52UCW"
    client.put(f"/api/products/{pid}", json={"fits_codes": " 12abc "})
    assert product(client, pid)["fits_codes"] == "12ABC"
    client.put(f"/api/products/{pid}", json={"price": 12})  # leaving it out keeps it
    assert product(client, pid)["fits_codes"] == "12ABC"


def test_seeded_docks_carry_their_charger_codes(client):
    tracker.seed_products()
    codes = {p["name"]: p["fits_codes"] for p in client.get("/api/products").get_json()}
    assert codes["Titan TXP charger dock A"] == "267RY"
    assert codes["Titan TXP charger dock B"] == "52UCW"


def test_shots_that_need_the_battery_are_flagged(client, make_product):
    pid = make_product(name="Titan TXP 18V undershelf battery holder")
    L = checks(client, pid)
    need = [c["label"] for c in L if c["needs_item"]]
    assert len(need) == 4 and any("Video" in x for x in need) and not any("Empty" in x for x in need)
    p = product(client, pid)
    assert p["item_word"] == "battery" and p["photos_item_left"] == 4
    client.put(f"/api/photo-checks/{L[0]['id']}", json={"taken": True})
    client.put(f"/api/photo-checks/{L[4]['id']}", json={"needs_item": 1})
    assert product(client, pid)["photos_item_left"] == 4
    assert product(client, make_product(name="Erbauer EXT 18V charger dock"))["item_word"] == "charger"


def test_upgrade_flags_existing_shots(client, make_product):
    pid = make_product(name="Holder")
    with tracker.app.app_context():
        c = tracker.db()
        c.execute("ALTER TABLE photo_checks RENAME TO pc_old")
        c.execute("CREATE TABLE photo_checks AS SELECT id,product_id,label,taken,uploaded,rank FROM pc_old")
        c.execute("DROP TABLE pc_old")
        c.commit()
    tracker.init_db()
    assert sum(c["needs_item"] for c in checks(client, pid)) == 4
