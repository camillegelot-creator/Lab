from sqlalchemy import or_

from .models import CatalogEntry


def catalog_search_condition(query):
    pattern = f"%{query}%"
    return or_(
        CatalogEntry.name.ilike(pattern),
        CatalogEntry.aliases.ilike(pattern),
        CatalogEntry.category.ilike(pattern),
        CatalogEntry.supplier.ilike(pattern),
        CatalogEntry.supplier_ref.ilike(pattern),
        CatalogEntry.manufacturer.ilike(pattern),
        CatalogEntry.manufacturer_ref.ilike(pattern),
        CatalogEntry.catalog_url.ilike(pattern),
        CatalogEntry.benchling_url.ilike(pattern),
        CatalogEntry.legacy_location.ilike(pattern),
        CatalogEntry.notes.ilike(pattern),
        CatalogEntry.attributes["legacy_id"].as_string().ilike(pattern),
        CatalogEntry.attributes["bank_number"].as_string().ilike(pattern),
        CatalogEntry.attributes["reference_raw"].as_string().ilike(pattern),
        CatalogEntry.attributes["source_reference"].as_string().ilike(pattern),
    )
