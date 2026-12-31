from html import unescape

from app.extensions import db
from app.models import CatalogEntry


def test_dashboard_preserves_filters_and_no_javascript_fallbacks(admin_client, app):
    with app.app_context():
        db.session.add_all(
            [
                CatalogEntry(
                    entry_type="product",
                    name=f"Synthetic product {index}",
                    legacy_location="Synthetic shelf",
                    attributes={},
                )
                for index in range(12)
            ]
        )
        db.session.commit()

    response = admin_client.get("/?q=Synthetic&type=product")
    assert response.status_code == 200
    text = unescape(response.get_data(as_text=True))
    assert 'href="/?type=product&q=Synthetic"' in text
    assert 'href="/?q=Synthetic"' in text
    assert 'href="/exports/catalog.csv?q=Synthetic&type=product"' in text
    assert '<input type="hidden" name="type" value="product">' in text
    assert 'name="next" value="/?q=Synthetic&type=product"' in text
    assert 'data-client-pagination data-page-size="10"' in text
    assert text.count('<tr class="result-row">') == 12
    assert '<tr class="result-row" hidden>' not in text
    assert 'data-results-pagination aria-label="Pagination" hidden' in text
    assert "data-relative-date datetime=" in text
    assert "Synthetic shelf" in text
    assert "Produit / réactif" in text
    assert 'title="Texte historique non relié"' in text
    assert '<button type="submit" class="button primary search-submit">' in text
    assert 'id="nav-toggle"' in text and " hidden>" in text


def test_navigation_permissions_are_unchanged(admin_client, editor_client, viewer_client):
    common = ("/protocols", "/suggestions", "/account/api-tokens")
    editor_only = ("/orders", "/imports")
    admin_only = ("/grants", "/admin/users", "/admin/categories", "/admin/audit")

    viewer = viewer_client.get("/").get_data(as_text=True)
    for url in common:
        assert f'href="{url}"' in viewer
    for url in editor_only + admin_only:
        assert f'href="{url}"' not in viewer
    assert "Nouvelle fiche" not in viewer

    editor = editor_client.get("/").get_data(as_text=True)
    for url in common + editor_only:
        assert f'href="{url}"' in editor
    for url in admin_only:
        assert f'href="{url}"' not in editor
    assert "Nouvelle fiche" in editor

    admin = admin_client.get("/").get_data(as_text=True)
    for url in common + editor_only + admin_only:
        assert f'href="{url}"' in admin


def test_english_design_system_labels_and_logout_name(admin_client, app):
    with app.app_context():
        db.session.add(CatalogEntry(entry_type="product", name="Synthetic product", attributes={}))
        db.session.commit()
    response = admin_client.post("/language", data={"locale": "en", "next": "/"})
    assert response.status_code == 302
    text = unescape(admin_client.get("/?q=Synthetic&type=product").get_data(as_text=True))
    assert 'lang="en"' in text
    assert "Skip to content" in text
    assert 'aria-label="Open menu"' in text
    assert 'data-label-close="Close menu"' in text
    assert "Administration" in text
    assert "Hello" in text
    assert "Products / reagents" in text
    assert "Product / reagent" in text
    assert "Cell lines" in text
    assert "Instant" in text
    assert "CSV export requested." in text
    assert "Results" in text
    assert "No pending imports" in text
    assert "Free-text locations remain unlinked" in text
    assert 'aria-label="Log out"' in text
    assert "fiche(s)" not in text
    assert 'name="next" value="/?q=Synthetic&type=product"' in text
