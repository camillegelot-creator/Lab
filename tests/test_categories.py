from html import unescape

from app.extensions import db
from app.models import CatalogEntry


def test_category_suggestions_and_variant_warning_remain_non_blocking(admin_client, app):
    with app.app_context():
        db.session.add(
            CatalogEntry(
                entry_type="product",
                name="Existing synthetic entry",
                category="Consommables",
                attributes={},
            )
        )
        db.session.commit()

    form = admin_client.get("/catalog/new").get_data(as_text=True)
    assert 'list="category-suggestions"' in form
    assert '<option value="Consommables"></option>' in form
    assert "Texte libre pour le moment" in form

    response = admin_client.post(
        "/catalog/new",
        data={
            "entry_type": "product",
            "name": "New synthetic entry",
            "category": "  consommables   ",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert "Fiche créée." in text
    assert "Variante de catégorie détectée : Consommables." in text
    assert "toast warning" in text
    with app.app_context():
        entry = db.session.scalar(
            db.select(CatalogEntry).where(CatalogEntry.name == "New synthetic entry")
        )
        assert entry.category == "consommables"


def test_category_variant_warning_is_translated(admin_client, app):
    with app.app_context():
        db.session.add(
            CatalogEntry(
                entry_type="product",
                name="Existing synthetic entry",
                category="Consommables",
                attributes={},
            )
        )
        db.session.commit()
    admin_client.post("/language", data={"locale": "en", "next": "/catalog/new"})

    response = admin_client.post(
        "/catalog/new",
        data={
            "entry_type": "product",
            "name": "New synthetic entry",
            "category": "consommables",
        },
        follow_redirects=True,
    )
    assert "Category variant detected: Consommables." in response.get_data(as_text=True)


def test_category_inventory_is_admin_only_and_read_only(
    admin_client, editor_client, viewer_client, app
):
    with app.app_context():
        db.session.add_all(
            [
                CatalogEntry(
                    entry_type="product",
                    name="Synthetic product A",
                    category="Consommables",
                    attributes={},
                ),
                CatalogEntry(
                    entry_type="product",
                    name="Synthetic product B",
                    category="Consommables",
                    attributes={},
                ),
                CatalogEntry(
                    entry_type="antibody",
                    name="Synthetic antibody",
                    category=" consommables ",
                    attributes={},
                ),
                CatalogEntry(
                    entry_type="plasmid",
                    name="Synthetic plasmid",
                    category="",
                    attributes={},
                ),
            ]
        )
        db.session.commit()
        before = db.session.scalars(
            db.select(CatalogEntry.category).order_by(CatalogEntry.name)
        ).all()

    assert editor_client.get("/admin/categories").status_code == 403
    assert viewer_client.get("/admin/categories").status_code == 403
    response = admin_client.get("/admin/categories")
    assert response.status_code == 200
    text = unescape(response.get_data(as_text=True))
    assert "Inventaire en lecture seule" in text
    assert 'tabindex="0" role="region" aria-label="Inventaire des catégories"' in text
    assert "Aucune modification automatique" in text
    assert "Consommables · 2" in text
    assert "consommables · 1" in text
    assert '<span class="reference">consommables</span>' in text
    assert 'href="/catalog?q=Consommables"' not in text
    assert 'href="/catalog?q=consommables"' not in text
    assert "Fiches sans catégorie" in text
    assert "Fusionner" not in text

    with app.app_context():
        after = db.session.scalars(
            db.select(CatalogEntry.category).order_by(CatalogEntry.name)
        ).all()
        assert after == before

    admin_client.post("/language", data={"locale": "en", "next": "/admin/categories"})
    english = admin_client.get("/admin/categories").get_data(as_text=True)
    assert "Read-only inventory" in english
    assert "No automatic changes" in english
    assert "Uncategorised entries" in english
