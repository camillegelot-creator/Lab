from app.extensions import db
from app.models import CatalogEntry, GrantAccount, Order, Protocol


def test_admin_pages_render(admin_client, app):
    with app.app_context():
        entry = CatalogEntry(entry_type="product", name="Product", attributes={})
        grant = GrantAccount(name="Grant", allowed_categories=[])
        order = Order(lab_code="CMD001", year=2026, ordered_by="CG", status="ordered")
        protocol = Protocol(title="Protocol", content="Content", version=1)
        db.session.add_all([entry, grant, order, protocol])
        db.session.commit()
        ids = {
            "entry": entry.id,
            "grant": grant.id,
            "order": order.id,
            "protocol": protocol.id,
        }
    urls = [
        "/",
        "/catalog",
        "/catalog/new",
        f"/catalog/{ids['entry']}",
        f"/catalog/{ids['entry']}/edit",
        "/catalog/units",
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
        "/admin/users",
        "/admin/categories",
        "/admin/audit",
        "/exports/catalog.csv",
        "/exports/units.csv",
        "/exports/orders.csv",
        "/exports/grants.csv",
        "/exports/audit.csv",
    ]
    for url in urls:
        response = admin_client.get(url)
        assert response.status_code == 200, url
