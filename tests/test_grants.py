from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.models import GrantAccount, Order


def test_estimated_balance_uses_reference_date_and_cancelled_status(app):
    with app.app_context():
        grant = GrantAccount(
            name="Grant test",
            reference_balance=Decimal("1000"),
            reference_date=date(2026, 1, 1),
            manual_adjustment=Decimal("50"),
        )
        before = Order(
            grant_account=grant,
            ordered_on=date(2025, 12, 31),
            declared_total=Decimal("100"),
            status="ordered",
        )
        after = Order(
            grant_account=grant,
            ordered_on=date(2026, 1, 2),
            declared_total=Decimal("200"),
            status="ordered",
        )
        cancelled = Order(
            grant_account=grant,
            ordered_on=date(2026, 1, 3),
            declared_total=Decimal("500"),
            status="cancelled",
        )
        db.session.add_all([grant, before, after, cancelled])
        db.session.commit()
        assert grant.spent_since_reference == Decimal("200")
        assert grant.estimated_balance == Decimal("850")


def test_grant_expiry_flags(app):
    with app.app_context():
        expired = GrantAccount(name="Old", eligible_until=date.today() - timedelta(days=1))
        soon = GrantAccount(name="Soon", eligible_until=date.today() + timedelta(days=30))
        later = GrantAccount(name="Later", eligible_until=date.today() + timedelta(days=180))
        assert expired.is_expired
        assert soon.is_expiring_soon
        assert not later.is_expiring_soon


def test_grant_form_rejects_invalid_date(admin_client, app):
    response = admin_client.post(
        "/grants/new",
        data={"name": "Invalid", "eligible_until": "not-a-date"},
    )
    assert response.status_code == 200
    assert "Date de fin invalide" in response.get_data(as_text=True)
    with app.app_context():
        assert (
            db.session.scalar(db.select(GrantAccount).where(GrantAccount.name == "Invalid")) is None
        )
