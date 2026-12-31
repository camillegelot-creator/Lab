from pathlib import Path

import pytest

from app.categories import category_suggestions
from app.extensions import db
from app.models import AuditEvent, CatalogEntry, CatalogTag, User
from app.tags import TAG_COLORS, default_tag_color, tag_color_key


@pytest.fixture
def tag_entry(app):
    with app.app_context():
        entry = CatalogEntry(
            entry_type="product",
            name="Synthetic product",
            aliases="Synthetic alias",
            category="Consommables",
            attributes={"packaging": "1 tube"},
        )
        db.session.add(entry)
        db.session.commit()
        return entry.id


def user_for(app, role):
    with app.app_context():
        return db.session.scalar(db.select(User).where(User.email == f"{role}@example.org"))


def add_tag(app, entry_id, role, text, color):
    with app.app_context():
        user = user_for(app, role)
        tag = CatalogTag(
            catalog_entry_id=entry_id,
            author_id=user.id,
            text=text,
            color=color,
        )
        db.session.add(tag)
        db.session.commit()
        return tag.id


def test_tag_create_trims_edges_uses_user_default_and_blocks_personal_duplicates(
    editor_client, admin_client, app, tag_entry
):
    response = editor_client.post(
        f"/catalog/{tag_entry}/tags",
        data={"text": "  Manip   PCR  "},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Tag ajouté." in response.get_data(as_text=True)

    with app.app_context():
        entry = db.session.get(CatalogEntry, tag_entry)
        editor = user_for(app, "editor")
        tag = db.session.scalar(db.select(CatalogTag))
        assert tag.text == "Manip   PCR"
        assert tag.color == default_tag_color(editor)
        assert entry.category == "Consommables"
        assert "Manip   PCR" not in category_suggestions()

    response = editor_client.post(
        f"/catalog/{tag_entry}/tags",
        data={"text": "Manip   PCR", "color": "blue"},
        follow_redirects=True,
    )
    assert "Vous avez déjà ce tag sur cette fiche." in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(CatalogTag.id))) == 1

    response = admin_client.post(
        f"/catalog/{tag_entry}/tags",
        data={"text": "Manip   PCR", "color": "green"},
        follow_redirects=True,
    )
    assert "Tag ajouté." in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(CatalogTag.id))) == 2
        other = CatalogEntry(entry_type="antibody", name="Other entry", attributes={})
        db.session.add(other)
        db.session.commit()
        other_id = other.id

    response = editor_client.post(
        f"/catalog/{other_id}/tags",
        data={"text": "Manip   PCR", "color": "blue"},
        follow_redirects=True,
    )
    assert "Tag ajouté." in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(CatalogTag.id))) == 3


def test_tag_case_and_spacing_variants_are_not_cleaned_or_merged(editor_client, app, tag_entry):
    for text in ("Manip PCR", "manip pcr", "Manip  PCR"):
        response = editor_client.post(
            f"/catalog/{tag_entry}/tags",
            data={"text": text, "color": "green"},
            follow_redirects=True,
        )
        assert "Tag ajouté." in response.get_data(as_text=True)

    with app.app_context():
        tags = db.session.scalars(db.select(CatalogTag)).all()
        assert {tag.text for tag in tags} == {"Manip PCR", "manip pcr", "Manip  PCR"}
        assert category_suggestions() == ["Consommables"]


def test_tag_validation_update_and_delete_are_audited(editor_client, app, tag_entry):
    first_id = add_tag(app, tag_entry, "editor", "First", "green")
    second_id = add_tag(app, tag_entry, "editor", "Second", "blue")

    response = editor_client.post(
        f"/catalog/tags/{first_id}/edit",
        data={"text": "Second", "color": "green"},
        follow_redirects=True,
    )
    assert "Vous avez déjà ce tag sur cette fiche." in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(CatalogTag, first_id).text == "First"

    response = editor_client.post(
        f"/catalog/tags/{first_id}/edit",
        data={"text": "  Updated manip  ", "color": "rose"},
        follow_redirects=True,
    )
    assert "Tag mis à jour." in response.get_data(as_text=True)
    with app.app_context():
        tag = db.session.get(CatalogTag, first_id)
        assert tag.text == "Updated manip"
        assert tag.color == "rose"

    for data, message in (
        ({"text": "", "color": "green"}, "Le texte du tag est obligatoire."),
        ({"text": "x" * 121, "color": "green"}, "Le tag ne peut pas dépasser 120 caractères."),
        ({"text": "Valid", "color": "invalid"}, "Couleur de tag invalide."),
    ):
        response = editor_client.post(
            f"/catalog/tags/{first_id}/edit",
            data=data,
            follow_redirects=True,
        )
        assert message in response.get_data(as_text=True)

    response = editor_client.post(f"/catalog/tags/{second_id}/delete", follow_redirects=True)
    assert "Tag supprimé." in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(CatalogTag, second_id) is None
        events = db.session.scalars(
            db.select(AuditEvent).where(AuditEvent.action.like("catalog_tag.%"))
        ).all()
        assert {event.action for event in events} == {"catalog_tag.update", "catalog_tag.delete"}
        update = next(event for event in events if event.action == "catalog_tag.update")
        assert update.details["before"] == {"text": "First", "color": "green"}
        assert update.details["after"] == {"text": "Updated manip", "color": "rose"}


def test_everyone_sees_all_tags_but_only_the_author_can_change_them(
    admin_client, editor_client, viewer_client, app, tag_entry
):
    with app.app_context():
        admin = db.session.scalar(db.select(User).where(User.email == "admin@example.org"))
        editor = db.session.scalar(db.select(User).where(User.email == "editor@example.org"))
        admin.name = "Alice Admin"
        editor.name = "Eric Editor"
        db.session.commit()
    admin_tag_id = add_tag(app, tag_entry, "admin", "Admin manip", "green")
    editor_tag_id = add_tag(app, tag_entry, "editor", "Editor manip", "blue")

    response = viewer_client.get(f"/catalog/{tag_entry}")
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Admin manip" in text
    assert "Editor manip" in text
    assert ">AA</span>" in text
    assert ">EE</span>" in text
    assert f'action="/catalog/tags/{admin_tag_id}/edit"' not in text
    assert f'action="/catalog/tags/{editor_tag_id}/edit"' not in text
    assert f'action="/catalog/{tag_entry}/tags"' in text
    assert "Admin manip" in viewer_client.get("/catalog").get_data(as_text=True)

    response = viewer_client.post(
        f"/catalog/{tag_entry}/tags",
        data={"text": "Viewer manip", "color": "cyan"},
        follow_redirects=True,
    )
    assert "Tag ajouté." in response.get_data(as_text=True)
    with app.app_context():
        viewer_tag = db.session.scalar(
            db.select(CatalogTag).where(CatalogTag.text == "Viewer manip")
        )
        viewer_tag_id = viewer_tag.id
    text = viewer_client.get(f"/catalog/{tag_entry}").get_data(as_text=True)
    assert f'action="/catalog/tags/{viewer_tag_id}/edit"' in text
    assert f'action="/catalog/tags/{admin_tag_id}/edit"' not in text

    assert (
        viewer_client.post(
            f"/catalog/tags/{admin_tag_id}/edit",
            data={"text": "Stolen", "color": "rose"},
        ).status_code
        == 403
    )
    assert viewer_client.post(f"/catalog/tags/{editor_tag_id}/delete").status_code == 403
    assert admin_client.post(f"/catalog/tags/{editor_tag_id}/delete").status_code == 403
    assert editor_client.post(f"/catalog/tags/{admin_tag_id}/delete").status_code == 403
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(CatalogTag.id))) == 3
        assert db.session.get(CatalogTag, admin_tag_id).text == "Admin manip"
        assert db.session.get(CatalogTag, editor_tag_id).text == "Editor manip"


def test_edit_contains_own_autocomplete_fixed_palette_and_no_javascript_forms(
    editor_client, app, tag_entry
):
    add_tag(app, tag_entry, "editor", "Culture cells", "green")
    add_tag(app, tag_entry, "admin", "Admin manip", "blue")

    response = editor_client.get(f"/catalog/{tag_entry}/edit")
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'list="own-tag-suggestions"' in text
    assert '<option value="Culture cells"></option>' in text
    assert '<option value="Admin manip"></option>' not in text
    assert f'method="post" action="/catalog/{tag_entry}/tags"' in text
    dashboard = editor_client.get("/").get_data(as_text=True)
    assert 'method="get"' in dashboard
    assert "<span>Filtrer</span>" in dashboard
    for key, meta in TAG_COLORS.items():
        assert f'value="{key}"' in text
        assert meta["label"] in text
    with app.app_context():
        editor = user_for(app, "editor")
        assert f'value="{default_tag_color(editor)}" selected' in text


def test_tag_search_exact_filter_and_my_tags_combine_with_type(editor_client, admin_client, app):
    with app.app_context():
        entries = [
            CatalogEntry(entry_type="product", name="Alpha", aliases="Shared alias", attributes={}),
            CatalogEntry(entry_type="antibody", name="Beta", attributes={}),
            CatalogEntry(entry_type="plasmid", name="Gamma", attributes={}),
            CatalogEntry(entry_type="product", name="Unrelated", attributes={}),
        ]
        db.session.add_all(entries)
        db.session.commit()
        ids = {entry.name: entry.id for entry in entries}
    add_tag(app, ids["Alpha"], "editor", "Manip PCR", "green")
    add_tag(app, ids["Beta"], "admin", "Manip PCR", "blue")
    add_tag(app, ids["Gamma"], "editor", "Culture", "violet")
    add_tag(app, ids["Unrelated"], "admin", "Other", "orange")

    for url in ("/?q=Manip", "/catalog?q=Manip"):
        text = editor_client.get(url).get_data(as_text=True)
        assert "Alpha" in text
        assert "Beta" in text
        assert "Gamma" not in text
        assert "Unrelated" not in text

    text = editor_client.get("/?mine=1&type=product").get_data(as_text=True)
    assert "Alpha" in text
    assert "Beta" not in text
    assert "Gamma" not in text
    assert "Unrelated" not in text
    assert "Mes tags uniquement" in text
    assert 'name="mine" value="1" checked' in text

    text = editor_client.get("/?tag=Manip+PCR").get_data(as_text=True)
    assert "Alpha" in text
    assert "Beta" in text
    assert "Gamma" not in text
    assert 'href="/?tag=Manip+PCR"' in text

    text = editor_client.get("/?tag=Manip+PCR&mine=1").get_data(as_text=True)
    assert "Alpha" in text
    assert "Beta" not in text
    text = admin_client.get("/?tag=Manip+PCR&mine=1").get_data(as_text=True)
    assert "Alpha" not in text
    assert "Beta" in text

    text = editor_client.get("/?tag=Manip+PCR&mine=1&type=antibody").get_data(as_text=True)
    assert "Aucun résultat" in text
    assert "Alpha" not in text
    assert "Beta" not in text

    exported = editor_client.get("/exports/catalog.csv?q=Manip").get_data(as_text=True)
    assert "Alpha" in exported
    assert "Beta" in exported
    assert "Gamma" not in exported
    assert "Unrelated" not in exported


def test_type_conversion_preserves_tags_and_category(admin_client, app, tag_entry):
    tag_id = add_tag(app, tag_entry, "editor", "Manip PCR", "green")

    response = admin_client.post(
        f"/catalog/{tag_entry}/edit",
        data={
            "entry_type": "antibody",
            "confirm_type_change": "1",
            "name": "Synthetic product",
            "category": "Consommables",
            "target": "p53",
            "species": "Human",
            "reference_raw": "SYN-REF-001",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        entry = db.session.get(CatalogEntry, tag_entry)
        tag = db.session.get(CatalogTag, tag_id)
        assert entry.entry_type == "antibody"
        assert entry.category == "Consommables"
        assert tag.catalog_entry_id == tag_entry
        assert tag.text == "Manip PCR"
        assert tag.color == "green"
        assert tag.author_id == user_for(app, "editor").id


def test_tag_interface_filters_and_flash_messages_are_translated(editor_client, app, tag_entry):
    add_tag(app, tag_entry, "editor", "Manip PCR", "green")
    editor_client.post("/language", data={"locale": "en", "next": f"/catalog/{tag_entry}/edit"})

    text = editor_client.get(f"/catalog/{tag_entry}/edit").get_data(as_text=True)
    assert "Free-text tags visible to the whole team." in text
    assert "Tag text" in text
    assert "Color" in text
    assert "Add a tag" in text
    assert "E.g. PCR experiment" in text
    assert "Other people's tags are read-only" in text

    text = editor_client.get("/?tag=Manip+PCR&mine=1").get_data(as_text=True)
    assert "My tags only" in text
    assert "Active tag" in text
    assert "Clear filter" in text

    response = editor_client.post(
        f"/catalog/{tag_entry}/tags",
        data={"text": "Second manip", "color": "blue"},
        follow_redirects=True,
    )
    assert "Tag added." in response.get_data(as_text=True)


def relative_luminance(color):
    channels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def test_tag_palette_has_accessible_contrast_and_user_default_colors(app):
    css = Path("app/static/design-system.css").read_text(encoding="utf-8")
    for key, meta in TAG_COLORS.items():
        background = relative_luminance(meta["background"])
        foreground = relative_luminance(meta["foreground"])
        contrast = (max(background, foreground) + 0.05) / (min(background, foreground) + 0.05)
        assert contrast >= 4.5, key
        assert f".tag-color-{key}" in css
        assert meta["background"] in css

    with app.app_context():
        users = db.session.scalars(db.select(User).order_by(User.id)).all()
        defaults = [default_tag_color(user) for user in users]
        assert len(set(defaults)) == len(users)
        assert all(color in TAG_COLORS for color in defaults)
        assert defaults == [default_tag_color(user) for user in users]
    assert tag_color_key("invalid") == "slate"
