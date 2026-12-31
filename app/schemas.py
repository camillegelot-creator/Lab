from .utils import clean_text, clean_url, normalize_key

EXPENSE_CATEGORIES = {
    "missions": "Frais de mission",
    "fonctionnement": "Fonctionnement",
    "prestations": "Prestations",
}
EXPENSE_CATEGORY_ALIASES = {
    "missions": "missions",
    "mission": "missions",
    "fraisdemission": "missions",
    "fraisdemissions": "missions",
    "fonctionnement": "fonctionnement",
    "prestations": "prestations",
    "prestation": "prestations",
}

ENTRY_TYPES = {
    "product": {"label": "Produit / réactif"},
    "antibody": {"label": "Anticorps"},
    "plasmid": {"label": "Plasmide"},
    "cell_line": {"label": "Lignée cellulaire"},
}

ATTRIBUTE_FIELDS = {
    "product": [
        {"name": "packaging", "label": "Conditionnement"},
        {"name": "source_orders", "label": "Commandes source"},
    ],
    "antibody": [
        {"name": "target", "label": "Cible"},
        {"name": "species", "label": "Espèce"},
        {"name": "isotype", "label": "Isotype"},
        {"name": "clone", "label": "Clone"},
        {"name": "if_application", "label": "IF"},
        {"name": "wb_application", "label": "WB"},
        {"name": "reference_raw", "label": "Référence source brute"},
    ],
    "plasmid": [
        {"name": "bank_number", "label": "Numéro de banque"},
        {"name": "source_reference", "label": "Origine / référence source"},
        {"name": "resistance_human", "label": "Résistance cellules humaines"},
        {"name": "resistance_bacteria", "label": "Résistance bactérienne"},
        {"name": "concentration_ng_ul", "label": "Concentration (ng/µl)"},
        {
            "name": "sequencing_status",
            "label": "Séquençage whole plasmid",
            "kind": "select",
            "options": ["", "completed", "requested", "unknown"],
        },
        {
            "name": "sequencing_provider",
            "label": "Prestataire de séquençage",
            "kind": "select",
            "options": ["", "Eurofins", "VectorBuilder", "other"],
        },
        {"name": "sequencing_date", "label": "Date de séquençage", "kind": "date"},
        {"name": "sequencing_result_url", "label": "Lien du résultat", "kind": "url"},
    ],
    "cell_line": [
        {"name": "legacy_id", "label": "Identifiant historique"},
        {"name": "base_cell_type", "label": "Type cellulaire de base"},
        {
            "name": "population_type",
            "label": "Population / clone",
            "kind": "select",
            "options": ["", "Pop", "Clone"],
        },
        {"name": "resistance", "label": "Résistance"},
        {"name": "verification", "label": "Vérification"},
        {"name": "origin_date", "label": "Origine et date"},
        {"name": "culture_medium", "label": "Milieu de culture"},
        {"name": "culture_medium_ref", "label": "Référence du milieu"},
        {"name": "culture_notes", "label": "Notes de culture"},
        {"name": "vials_minus80_declared", "label": "Tubes −80 déclarés"},
        {"name": "vials_nitrogen_declared", "label": "Tubes azote liquide déclarés"},
    ],
}

CORRECTION_PROFILE = "catalog_corrections"
CORRECTION_SHEET = "À réimporter"

IMPORT_PROFILES = {
    "products_cg": {
        "label": "Produits CG",
        "description": "Feuille « Produits CG » du classeur Produits_CG.xlsx.",
        "target": "catalog",
        "sensitive": False,
    },
    "antibodies": {
        "label": "Anticorps",
        "description": "Tableau principal et tableau latéral du classeur anticorps updated.",
        "target": "catalog",
        "sensitive": False,
    },
    "plasmids": {
        "label": "Plasmides",
        "description": "Banque de plasmides avec liens Benchling et séquençage.",
        "target": "catalog",
        "sensitive": False,
    },
    "cell_lines": {
        "label": "Lignées et boîtes −80 °C",
        "description": "Fiches lignées, milieux et grilles 9 × 9 de l’onglet −80 °C.",
        "target": "catalog",
        "sensitive": False,
    },
    CORRECTION_PROFILE: {
        "label": "Corrections du catalogue par UUID",
        "description": (
            "Feuille « À réimporter » : modification ciblée de fiches existantes, sans création."
        ),
        "target": "catalog",
        "sensitive": False,
    },
    "orders_cg": {
        "label": "Commandes annuelles CG",
        "description": "Feuilles 2023 à 2026, lignes « Commandé par = CG » uniquement.",
        "target": "orders",
        "sensitive": True,
    },
    "order_admin": {
        "label": "Commandes et infos administratives",
        "description": (
            "Lab orders and Ref.xlsx, avec facturation/livraison dans un espace restreint."
        ),
        "target": "orders",
        "sensitive": True,
    },
    "agent": {
        "label": "Agent — prévalidation",
        "description": "Ajouts catalogue, emplacements, tubes de lignées et protocoles via l’API.",
        "target": "catalog",
        "sensitive": False,
        "api_only": True,
    },
}

CG_ALIASES = {"cg", "cam", "camille", "camillegelot"}


def is_cg_user(value):
    return normalize_key(value) in CG_ALIASES


def parse_expense_category(value):
    raw_value = clean_text(value)
    if not raw_value:
        return ""
    category = EXPENSE_CATEGORY_ALIASES.get(normalize_key(raw_value))
    if category is None:
        raise ValueError("Catégorie de dépense invalide.")
    return category


def entry_type_for_category(value):
    key = normalize_key(value)
    if "anticorps" in key:
        return "antibody"
    if key in {"cellules", "lignesscellulaires", "lignecellulaire"}:
        return "cell_line"
    return "product"


def validate_catalog_data(data):
    if not data.get("name"):
        raise ValueError("Le nom est obligatoire.")
    if data.get("entry_type") not in ENTRY_TYPES:
        raise ValueError("Type de fiche inconnu.")
    for field in ("catalog_url", "benchling_url"):
        data[field] = clean_url(data.get(field, ""))
    if data.get("entry_type") != "plasmid" and data.get("benchling_url"):
        raise ValueError("Un lien Benchling est réservé aux plasmides.")
    attributes = data.get("attributes") or {}
    if attributes.get("sequencing_result_url"):
        attributes["sequencing_result_url"] = clean_url(attributes["sequencing_result_url"])
    data["attributes"] = attributes
    return data
