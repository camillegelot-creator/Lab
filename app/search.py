from sqlalchemy import and_, or_

from .models import CatalogEntry, CatalogTag


def catalog_search_condition(query):
    pattern = f"%{query}%"
    return or_(
        CatalogEntry.name.ilike(pattern),
        CatalogEntry.aliases.ilike(pattern),
        CatalogEntry.tags.any(CatalogTag.text.ilike(pattern)),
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


def apply_catalog_filters(
    statement,
    query="",
    entry_type="",
    tag_filter="",
    mine_only=False,
    user_id=None,
):
    if entry_type:
        statement = statement.where(CatalogEntry.entry_type == entry_type)
    if query:
        statement = statement.where(catalog_search_condition(query))
    if tag_filter or mine_only:
        criteria = []
        if tag_filter:
            criteria.append(CatalogTag.text == tag_filter)
        if mine_only:
            criteria.append(CatalogTag.author_id == user_id)
        statement = statement.where(CatalogEntry.tags.any(and_(*criteria)))
    return statement
