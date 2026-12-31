from html.parser import HTMLParser
from pathlib import Path


class PreviewParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.references = []
        self.assets = []
        self.labels = []
        self.buttons_without_type = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if attributes.get("id"):
            self.ids.append(attributes["id"])
        if tag == "use" and attributes.get("href", "").startswith("#"):
            self.references.append(attributes["href"][1:])
        if tag == "script" and attributes.get("src"):
            self.assets.append(attributes["src"])
        if tag == "link" and attributes.get("href"):
            self.assets.append(attributes["href"])
        if tag == "label" and attributes.get("for"):
            self.labels.append(attributes["for"])
        if tag == "button" and not attributes.get("type"):
            self.buttons_without_type.append(attributes)


def test_design_preview_and_assets_are_available(client):
    response = client.get("/static/preview/recherche.html")
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert 'id="before-view"' in text
    assert 'id="after-view"' in text
    assert "données fictives" in text
    assert "{{" not in text
    assert client.get("/static/preview/preview.css").status_code == 200
    assert client.get("/static/preview/preview.js").status_code == 200


def test_design_preview_has_valid_local_references_and_accessible_controls():
    root = Path(__file__).parents[1]
    html = (root / "app/static/preview/recherche.html").read_text(encoding="utf-8")
    parser = PreviewParser()
    parser.feed(html)
    assert len(parser.ids) == len(set(parser.ids))
    assert set(parser.references) <= set(parser.ids)
    assert "demo-q" in parser.labels
    assert not parser.buttons_without_type
    assert all(not asset.startswith(("https:", "http:", "//")) for asset in parser.assets)
    assert 'aria-live="polite"' in html
    css = (root / "app/static/preview/preview.css").read_text(encoding="utf-8")
    assert ":focus-visible" in css
    assert "prefers-reduced-motion" in css
