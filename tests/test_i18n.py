import ast
from pathlib import Path

from app.extensions import db
from app.i18n import TEXT_NODE, TRANSLATABLE_ATTRIBUTE, template_segments
from app.models import (
    CatalogEntry,
    GrantAccount,
    ImportBatch,
    Order,
    PhysicalUnit,
    Protocol,
    StorageLocation,
    User,
)
from app.translations_en import EN_TRANSLATIONS


def set_language(client, locale, next_url="/"):
    return client.post("/language", data={"locale": locale, "next": next_url})


def test_language_defaults_to_french_and_remembers_english(client):
    response = client.get("/login")
    text = response.get_data(as_text=True)
    assert 'lang="fr"' in text
    assert "Connexion à Lab" in text

    response = set_language(client, "en", "/login")
    assert response.status_code == 302
    assert "lab_locale=en" in response.headers["Set-Cookie"]
    assert "HttpOnly" in response.headers["Set-Cookie"]
    assert "Max-Age=31536000" in response.headers["Set-Cookie"]

    response = client.get("/login")
    text = response.get_data(as_text=True)
    assert 'lang="en"' in text
    assert "Sign in to Lab" in text
    assert "Password" in text
    assert "Language" in text
    assert "Connexion à Lab" not in text

    set_language(client, "fr", "/login")
    assert "Connexion à Lab" in client.get("/login").get_data(as_text=True)


def test_language_rejects_invalid_locale_and_external_redirect(client):
    assert set_language(client, "de").status_code == 400
    response = set_language(client, "en", "https://example.com/phishing")
    assert response.status_code == 302
    assert response.headers["Location"] == "/"


def test_api_error_uses_accept_language(client):
    response = client.get("/api/v1/catalog_entries")
    assert response.get_json()["error"]["message"] == "Jeton Bearer requis."
    response = client.get(
        "/api/v1/catalog_entries",
        headers={"Accept-Language": "en-US,en;q=0.9"},
    )
    assert response.get_json()["error"]["message"] == "Bearer token required."


def test_english_admin_pages_render(admin_client, app):
    with app.app_context():
        admin = db.session.scalar(db.select(User).where(User.email == "admin@example.org"))
        entry = CatalogEntry(
            entry_type="product",
            name="Product A",
            notes="Ne pas traduire",
            attributes={"packaging": "1 tube"},
        )
        location = StorageLocation(name="Box", location_type="box")
        grant = GrantAccount(name="Grant", allowed_categories=[])
        order = Order(lab_code="CMD001", year=2026, ordered_by="CG", status="ordered")
        protocol = Protocol(title="Protocol", content="Contenu en français", version=1)
        db.session.add_all([entry, location, grant, order, protocol])
        db.session.flush()
        unit = PhysicalUnit(catalog_entry=entry, storage_location=location, position="A1")
        batch = ImportBatch(
            filename="synthetic.xlsx",
            profile="products_cg",
            file_path="",
            created_by_id=admin.id,
        )
        db.session.add_all([unit, batch])
        db.session.commit()
        ids = {
            "entry": entry.id,
            "location": location.id,
            "grant": grant.id,
            "order": order.id,
            "protocol": protocol.id,
            "unit": unit.id,
            "batch": batch.id,
        }

    assert set_language(admin_client, "en").status_code == 302
    urls = [
        "/",
        "/catalog",
        "/catalog/new",
        f"/catalog/{ids['entry']}",
        f"/catalog/{ids['entry']}/edit",
        f"/catalog/{ids['entry']}/units/new",
        "/catalog/units",
        f"/catalog/units/{ids['unit']}/edit",
        "/catalog/locations",
        "/catalog/locations/new",
        "/orders",
        "/orders/new",
        f"/orders/{ids['order']}",
        f"/orders/{ids['order']}/edit",
        f"/orders/{ids['order']}/admin",
        "/grants",
        "/grants/new",
        f"/grants/{ids['grant']}",
        f"/grants/{ids['grant']}/edit",
        "/protocols",
        "/protocols/new",
        f"/protocols/{ids['protocol']}",
        f"/protocols/{ids['protocol']}/edit",
        "/imports",
        "/imports/new",
        f"/imports/{ids['batch']}",
        "/account/api-tokens",
        "/admin/users",
        "/admin/categories",
        "/admin/audit",
    ]
    for url in urls:
        response = admin_client.get(url)
        assert response.status_code == 200, url
        assert 'lang="en"' in response.get_data(as_text=True), url

    dashboard = admin_client.get("/").get_data(as_text=True)
    assert "Laboratory search" in dashboard
    assert "Physical units" in dashboard
    assert "Product A" in dashboard
    detail = admin_client.get(f"/catalog/{ids['entry']}").get_data(as_text=True)
    assert "Supplier reference" in detail
    assert "Ne pas traduire" in detail
    protocol = admin_client.get(f"/protocols/{ids['protocol']}").get_data(as_text=True)
    assert "Contenu en français" in protocol
    catalog = admin_client.get("/catalog").get_data(as_text=True)
    assert "1 entry" in catalog
    assert "fiche(s)" not in catalog
    catalog_form = admin_client.get("/catalog/new").get_data(as_text=True)
    assert 'value="product"' in catalog_form
    assert "&#34;" not in catalog_form
    order_admin = admin_client.get(f"/orders/{ids['order']}/admin").get_data(as_text=True)
    assert "administrator access is logged" in order_admin
    assert "accès administrateur journalisé" not in order_admin
    unit_form = admin_client.get(f"/catalog/{ids['entry']}/units/new").get_data(as_text=True)
    assert "New physical unit" in unit_form
    assert "New order" in admin_client.get("/orders/new").get_data(as_text=True)
    assert "New account / grant" in admin_client.get("/grants/new").get_data(as_text=True)
    protocol_form = admin_client.get(f"/protocols/{ids['protocol']}/edit").get_data(as_text=True)
    assert "New version of protocol" in protocol_form


def test_english_flash_message_is_translated(admin_client):
    set_language(admin_client, "en")
    response = admin_client.post("/protocols/new", data={"title": "", "content": ""})
    text = response.get_data(as_text=True)
    assert "A title is required." in text
    assert "Le titre est obligatoire." not in text


def test_static_template_texts_have_english_translations():
    ignored = {
        '" data-label-close="',
        '" data-toast-message="',
        '" hidden>',
        '" href="',
        '" role="',
        'Z" title="',
        '" disabled>',
        '" name="',
        '" name="color">',
        '" name="text" value="',
        '" required value="',
        '" title="',
        '" rel="noopener noreferrer">',
        '" role="status">',
        '" style="border:0;padding:0;margin:22px 0;"',
        '" type="',
        '" value="',
        '">v',
        "9x9",
        "A1, B2…",
        "Agent — Alice",
        'aria-current="page"',
        'aria-current="true"',
        "Benchling",
        "EN",
        "FR",
        "Lab",
        "SIRET",
        "checked",
        'class="entry-delete"',
        'class="pre-line"',
        "hidden",
        "lab-internal",
        "selected",
        "· v",
    }
    missing = {}
    for path in Path("app/templates").rglob("*.html"):
        for literal, segment in template_segments(path.read_text(encoding="utf-8")):
            if not literal:
                continue
            if "<" in segment:
                values = TEXT_NODE.findall(segment)
                values += [match[2] for match in TRANSLATABLE_ATTRIBUTE.findall(segment)]
            else:
                values = [segment]
            for value in values:
                core = value.strip()
                if (
                    not core
                    or not any(char.isalpha() for char in core)
                    or core in ignored
                    or core in EN_TRANSLATIONS
                    or core.startswith("{")
                    or "addEventListener" in core
                ):
                    continue
                missing.setdefault(core, set()).add(str(path))
    assert not missing, missing


def test_constant_user_facing_python_messages_have_english_translations():
    missing = {}
    for path in Path("app").rglob("*.py"):
        if path.name == "translations_en.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            if isinstance(node.func, ast.Name):
                name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                name = node.func.attr
            else:
                continue
            index = {"flash": 0, "ValueError": 0, "ClickException": 0, "ApiError": 2}.get(name)
            if index is None or len(node.args) <= index:
                continue
            argument = node.args[index]
            if (
                isinstance(argument, ast.Constant)
                and isinstance(argument.value, str)
                and argument.value not in EN_TRANSLATIONS
            ):
                missing.setdefault(argument.value, set()).add(f"{path}:{node.lineno}")
    assert not missing, missing
