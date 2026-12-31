import click
from flask.cli import with_appcontext

from .extensions import db
from .models import User
from .utils import clean_text


@click.command("create-user")
@click.option("--email", required=True)
@click.option("--name", required=True)
@click.option("--role", type=click.Choice(["admin", "editor", "viewer"]), default="viewer")
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
@with_appcontext
def create_user(email, name, role, password):
    email = clean_text(email).lower()
    if len(password) < 12:
        raise click.ClickException("Le mot de passe doit contenir au moins 12 caractères.")
    if db.session.scalar(db.select(User).where(User.email == email)):
        raise click.ClickException("Un utilisateur existe déjà avec cet e-mail.")
    user = User(email=email, name=clean_text(name), role=role, active=True)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    click.echo(f"Utilisateur créé : {email} ({role})")


@click.command("list-users")
@with_appcontext
def list_users():
    for user in db.session.scalars(db.select(User).order_by(User.email)):
        state = "actif" if user.active else "désactivé"
        click.echo(f"{user.email}\t{user.name}\t{user.role}\t{state}")


@click.command("init-db")
@with_appcontext
def init_db():
    db.create_all()
    click.echo("Base initialisée. Pour la production, utiliser les migrations Flask-Migrate.")


def init_app(app):
    app.cli.add_command(create_user)
    app.cli.add_command(list_users)
    app.cli.add_command(init_db)
