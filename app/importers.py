import hashlib
import json
import re
import uuid
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import load_workbook

from .schemas import (
    CORRECTION_PROFILE,
    CORRECTION_SHEET,
    ENTRY_TYPES,
    entry_type_for_category,
    is_cg_user,
    parse_expense_category,
)
from .utils import (
    clean_text,
    clean_url,
    multiline_text,
    normalize_key,
    parse_date_value,
    parse_decimal,
    split_product_lines,
)


@dataclass
class ImportItem:
    target_type: str
    source_key: str
    row_number: int
    data: dict
    message: str = ""
    related: list = field(default_factory=list)
    source_sheet: str = ""


def hashed_key(profile, *parts):
    raw = ":".join(clean_text(part) for part in parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"{profile}:{digest}"


def legacy_number(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return clean_text(value)
    if isinstance(value, int | float):
        return str(int(value)) if float(value).is_integer() else clean_text(value)
    text = clean_text(value)
    if re.fullmatch(r"\d+(?:\.0+)?", text):
        return str(int(float(text)))
    return text


def decimal_string(value):
    parsed = parse_decimal(value)
    return str(parsed) if parsed is not None else ""


def iso_date(value):
    parsed = parse_date_value(value)
    return parsed.isoformat() if parsed else ""


def catalog_data(entry_type, name, **values):
    data = {
        "entry_type": entry_type,
        "name": clean_text(name),
        "aliases": "",
        "category": "",
        "supplier": "",
        "supplier_ref": "",
        "manufacturer": "",
        "manufacturer_ref": "",
        "catalog_url": "",
        "benchling_url": "",
        "legacy_location": "",
        "notes": "",
        "attributes": {},
    }
    attributes = values.pop("attributes", {})
    data.update(values)
    data["attributes"].update(attributes)
    return data


def worksheet(workbook, name):
    if name not in workbook.sheetnames:
        raise ValueError(
            f"Feuille « {name} » introuvable. Feuilles : {', '.join(workbook.sheetnames)}"
        )
    return workbook[name]


def parse_products_cg(workbook):
    ws = worksheet(workbook, "Produits CG")
    items = []
    for row in range(6, ws.max_row + 1):
        name = clean_text(ws.cell(row, 3).value)
        if not name:
            continue
        category = clean_text(ws.cell(row, 2).value)
        supplier = clean_text(ws.cell(row, 5).value)
        reference = clean_text(ws.cell(row, 4).value)
        entry_type = entry_type_for_category(category)
        data = catalog_data(
            entry_type,
            name,
            category=category,
            supplier=supplier,
            supplier_ref=reference,
            catalog_url=clean_text(ws.cell(row, 9).value),
            notes=multiline_text(ws.cell(row, 10).value),
            attributes={
                "packaging": clean_text(ws.cell(row, 8).value),
                "source_orders": multiline_text(ws.cell(row, 6).value),
                "last_order": iso_date(ws.cell(row, 7).value) or clean_text(ws.cell(row, 7).value),
            },
        )
        items.append(
            ImportItem(
                "catalog_entry",
                hashed_key("products_cg", name, supplier, reference),
                row,
                data,
            )
        )
    return items, []


def antibody_data(name, reference, species, isotype, if_value, wb_value, location, notes):
    reference = multiline_text(reference)
    catalog_url = ""
    supplier = ""
    if reference.startswith(("http://", "https://")):
        catalog_url = clean_url(reference.split()[0])
        reference = ""
    elif ";" in reference:
        supplier = clean_text(reference.split(";", 1)[0])
    return catalog_data(
        "antibody",
        name,
        supplier=supplier,
        catalog_url=catalog_url,
        legacy_location=clean_text(location),
        notes=multiline_text(notes),
        attributes={
            "species": clean_text(species),
            "isotype": clean_text(isotype),
            "if_application": multiline_text(if_value),
            "wb_application": multiline_text(wb_value),
            "reference_raw": reference,
        },
    )


def parse_antibodies(workbook):
    ws = worksheet(workbook, "Antibodies")
    items = []
    for row in range(2, ws.max_row + 1):
        left_name = clean_text(ws.cell(row, 1).value)
        if left_name:
            reference = ws.cell(row, 2).value
            data = antibody_data(
                left_name,
                reference,
                ws.cell(row, 3).value,
                ws.cell(row, 4).value,
                ws.cell(row, 5).value,
                ws.cell(row, 6).value,
                ws.cell(row, 7).value,
                ws.cell(row, 8).value,
            )
            items.append(
                ImportItem(
                    "catalog_entry",
                    hashed_key(
                        "antibodies",
                        "left",
                        left_name,
                        reference,
                        data["attributes"]["species"],
                        data["attributes"]["isotype"],
                    ),
                    row,
                    data,
                )
            )
        right_name = clean_text(ws.cell(row, 9).value)
        if right_name:
            reference = ws.cell(row, 10).value
            data = antibody_data(
                right_name,
                reference,
                ws.cell(row, 11).value,
                ws.cell(row, 12).value,
                ws.cell(row, 14).value,
                ws.cell(row, 15).value,
                ws.cell(row, 13).value,
                ws.cell(row, 16).value,
            )
            items.append(
                ImportItem(
                    "catalog_entry",
                    hashed_key(
                        "antibodies",
                        "right",
                        right_name,
                        reference,
                        data["attributes"]["species"],
                        data["attributes"]["isotype"],
                    ),
                    row,
                    data,
                    "Entrée du tableau latéral à vérifier.",
                )
            )
    return items, []


def parse_plasmids(workbook):
    ws = worksheet(workbook, "Feuil1")
    items = []
    warnings = []
    for row in range(3, ws.max_row + 1):
        bank_number = legacy_number(ws.cell(row, 1).value)
        name = clean_text(ws.cell(row, 5).value)
        if not bank_number and not name:
            continue
        locations = [
            clean_text(ws.cell(row, 9).value),
            clean_text(ws.cell(row, 10).value),
        ]
        sequencing = normalize_key(ws.cell(row, 11).value)
        data = catalog_data(
            "plasmid",
            name,
            benchling_url=clean_text(ws.cell(row, 3).value),
            legacy_location=" / ".join(value for value in locations if value),
            notes=multiline_text(ws.cell(row, 12).value),
            attributes={
                "bank_number": bank_number,
                "source_reference": multiline_text(ws.cell(row, 4).value),
                "resistance_human": clean_text(ws.cell(row, 6).value),
                "resistance_bacteria": clean_text(ws.cell(row, 7).value),
                "concentration_ng_ul": decimal_string(ws.cell(row, 8).value),
                "sequencing_status": "completed" if sequencing == "yes" else "",
                "sequencing_provider": "",
                "sequencing_date": iso_date(ws.cell(row, 2).value),
                "sequencing_result_url": "",
                "legacy_date": iso_date(ws.cell(row, 2).value) or clean_text(ws.cell(row, 2).value),
            },
        )
        message = ""
        if not name:
            message = "Nom manquant : ligne à compléter avant import."
            warnings.append(f"Ligne {row} : plasmide {bank_number or '?'} sans nom.")
        if sequencing == "yes":
            data["attributes"]["sequencing_provider"] = ""
        items.append(
            ImportItem(
                "catalog_entry",
                f"plasmids:{bank_number}" if bank_number else hashed_key("plasmids", row, name),
                row,
                data,
                message,
            )
        )
    return items, warnings


ROW_LETTERS = ["A", "B", "C", "D", "E", "F", "G", "H", "J"]


def numeric_id_list(value):
    if value is None:
        return []
    if isinstance(value, int | float) and not isinstance(value, bool):
        return [int(value)] if float(value).is_integer() else []
    return [int(value) for value in re.findall(r"\d+", str(value))]


def vial_counts(value):
    if value is None:
        return []
    counts = [int(value) for value in re.findall(r"x\s*(\d+)", str(value), re.I)]
    counts.extend(int(value) for value in re.findall(r"\(\+\s*(\d+)\)", str(value)))
    return counts


def fill_color(cell):
    color = cell.fill.fgColor
    return color.rgb if color.type == "rgb" else ""


def location_item(source_key, row, name, location_type, parent_source_key="", **values):
    data = {
        "name": name,
        "location_type": location_type,
        "parent_source_key": parent_source_key,
        "temperature": "",
        "format": "",
        "notes": "",
    }
    data.update(values)
    return ImportItem("storage_location", source_key, row, data)


def unit_item(source_key, row, box_name, location_key, position, **values):
    data = {
        "parent_source_key": "",
        "location_source_key": location_key,
        "legacy_name": "",
        "label": f"{box_name} {position}".strip(),
        "position": position,
        "lot": "",
        "quantity": 1,
        "unit": "tube",
        "expiry_date": None,
        "status": "active",
        "legacy_location": box_name,
        "notes": "",
        "source_metadata": {},
    }
    data.update(values)
    return ImportItem("physical_unit", source_key, row, data)


def parse_media_sheet(workbook, warnings):
    media_info = {}
    media = worksheet(workbook, "Media")
    for row in range(4, media.max_row + 1):
        cell_name = clean_text(media.cell(row, 1).value)
        medium = clean_text(media.cell(row, 2).value)
        if not cell_name and not medium:
            continue
        if not cell_name:
            warnings.append(f"Media ligne {row} : nom de lignée manquant ; milieu ignoré.")
            continue
        key = normalize_key(cell_name)
        if key in media_info:
            warnings.append(
                f"Media ligne {row} : plusieurs milieux pour « {cell_name} » ; "
                "seul le premier est retenu."
            )
            continue
        details = [
            f"Milieu : {medium}" if medium else "",
            f"Référence : {clean_text(media.cell(row, 3).value)}",
            f"SVF / PenStrep : {clean_text(media.cell(row, 4).value)}",
            f"Ajouts : {multiline_text(media.cell(row, 5).value)}",
            f"Sélection : {multiline_text(media.cell(row, 6).value)}",
            f"Commentaire : {multiline_text(media.cell(row, 7).value)}",
        ]
        culture_notes = "\n".join(
            line for line in details if line and not line.endswith(" : ")
        )
        media_info[key] = {
            "culture_medium": medium,
            "culture_medium_ref": clean_text(media.cell(row, 3).value),
            "culture_notes": culture_notes,
        }
    return media_info


def parse_cell_lines(workbook):
    ws = worksheet(workbook, "Cell lines")
    items = []
    warnings = []
    master_ids = set()
    media_info = parse_media_sheet(workbook, warnings)
    matched_media = set()
    for row in range(2, ws.max_row + 1):
        legacy_id = legacy_number(ws.cell(row, 1).value)
        name = clean_text(ws.cell(row, 2).value)
        if not legacy_id and not name:
            continue
        if legacy_id:
            master_ids.add(legacy_id)
        population = clean_text(ws.cell(row, 4).value).capitalize()
        media_data = {}
        if name:
            media_key = normalize_key(name)
            media_data = media_info.get(media_key, {})
            if media_data:
                matched_media.add(media_key)
        data = catalog_data(
            "cell_line",
            name,
            notes=multiline_text(ws.cell(row, 5).value),
            attributes={
                "legacy_id": legacy_id,
                "base_cell_type": clean_text(ws.cell(row, 3).value),
                "population_type": population,
                "resistance": clean_text(ws.cell(row, 6).value),
                "verification": multiline_text(ws.cell(row, 7).value),
                "origin_date": multiline_text(ws.cell(row, 8).value),
                **media_data,
                "vials_minus80_declared": legacy_number(ws.cell(row, 9).value),
                "vials_nitrogen_declared": legacy_number(ws.cell(row, 10).value),
            },
        )
        message = "" if name else "Nom manquant : ligne à compléter avant import."
        items.append(
            ImportItem(
                "catalog_entry",
                f"cell_lines:{legacy_id}" if legacy_id else hashed_key("cell_lines", row, name),
                row,
                data,
                message,
            )
        )

    for key in set(media_info) - matched_media:
        warnings.append(
            f"Feuille Media : lignée « {key} » absente de la feuille Cell lines ; "
            "milieu ignoré."
        )

    items.extend(
        [
            location_item("cell_lines:root", 1, "Laboratoire", "room"),
            location_item(
                "cell_lines:freezer_minus80",
                1,
                "Congélateur −80 °C",
                "freezer",
                "cell_lines:root",
                temperature="−80 °C",
            ),
        ]
    )

    box_ws = worksheet(workbook, "-80°C")
    headers = [
        row
        for row in range(1, box_ws.max_row + 1)
        if "BOITE" in clean_text(box_ws.cell(row, 2).value).upper()
    ]
    for index, start in enumerate(headers):
        end = headers[index + 1] - 1 if index + 1 < len(headers) else box_ws.max_row
        raw_name = multiline_text(box_ws.cell(start, 2).value).replace("\n", " ")
        match = re.search(r"n°\s*(\d+)", raw_name, re.I)
        box_number = int(match.group(1)) if match else index + 1
        box_name = f"Boîte {box_number} — {raw_name}"
        box_key = f"cell_lines:box:{box_number}"
        items.append(
            location_item(
                box_key,
                start,
                box_name,
                "box",
                "cell_lines:freezer_minus80",
                temperature="−80 °C",
                format="9x9",
            )
        )
        grid_counts = Counter()
        side_counts = Counter()
        side_names = {}
        side_rows = {}
        for row in range(start, min(start + 8, end) + 1):
            for column in range(8, 17):
                cell = box_ws.cell(row, column)
                if cell.value is None:
                    continue
                position = f"{ROW_LETTERS[row - start]}{column - 7}"
                raw_value = cell.value
                legacy_id = legacy_number(raw_value)
                is_numeric = bool(
                    isinstance(raw_value, int | float)
                    and not isinstance(raw_value, bool)
                    and float(raw_value).is_integer()
                ) or bool(re.fullmatch(r"\d+(?:\.0+)?", clean_text(raw_value)))
                metadata = {"cell": cell.coordinate, "fill": fill_color(cell)}
                if is_numeric:
                    grid_counts[legacy_id] += 1
                    parent_key = f"cell_lines:{legacy_id}"
                    status = "active"
                    message = ""
                    legacy_name = ""
                else:
                    parent_key = ""
                    status = "needs_review"
                    message = "Libellé texte à rattacher manuellement à une fiche lignée."
                    legacy_name = clean_text(raw_value)
                    warnings.append(
                        f"Boîte {box_number}, {cell.coordinate} : libellé « {legacy_name} » "
                        "à rattacher."
                    )
                items.append(
                    unit_item(
                        f"cell_lines:unit:box:{box_number}:{position}",
                        row,
                        box_name,
                        box_key,
                        position,
                        parent_source_key=parent_key,
                        legacy_name=legacy_name,
                        status=status,
                        notes=message,
                        source_metadata=metadata,
                    )
                )

        for row in range(start + 1, end + 1):
            side_name = clean_text(box_ws.cell(row, 4).value)
            raw_id = box_ws.cell(row, 5).value
            raw_vials = box_ws.cell(row, 6).value
            if not side_name or raw_id is None or raw_vials is None:
                continue
            if normalize_key(side_name) == "cellline":
                continue
            ids = numeric_id_list(raw_id)
            counts = vial_counts(raw_vials)
            if not ids:
                quantity = sum(counts)
                if quantity:
                    items.append(
                        unit_item(
                            f"cell_lines:side:box:{box_number}:row:{row}",
                            row,
                            box_name,
                            box_key,
                            "",
                            legacy_name=side_name,
                            quantity=quantity,
                            status="needs_review",
                            notes=(
                                "Ligne latérale sans identifiant numérique ; "
                                "rattachement à vérifier."
                            ),
                            source_metadata={"cell": f"D{row}:F{row}"},
                        )
                    )
                continue
            if len(ids) == 1 and len(counts) != 1:
                counts = [sum(counts)]
            if len(ids) != len(counts):
                warnings.append(
                    f"Boîte {box_number}, ligne {row} : identifiants et quantités "
                    "ne correspondent pas."
                )
                continue
            for legacy_id, quantity in zip(ids, counts, strict=True):
                key = str(legacy_id)
                side_counts[key] += quantity
                side_names[key] = side_name
                side_rows.setdefault(key, row)

        for legacy_id in sorted(set(grid_counts) | set(side_counts), key=int):
            grid_quantity = grid_counts[legacy_id]
            side_quantity = side_counts[legacy_id]
            if legacy_id not in master_ids:
                warnings.append(
                    f"Boîte {box_number} : identifiant {legacy_id} absent de la feuille Cell lines."
                )
            difference = side_quantity - grid_quantity
            if difference > 0:
                row = side_rows.get(legacy_id, start)
                items.append(
                    unit_item(
                        f"cell_lines:side:box:{box_number}:id:{legacy_id}:row:{row}",
                        row,
                        box_name,
                        box_key,
                        "",
                        parent_source_key=f"cell_lines:{legacy_id}",
                        legacy_name=side_names.get(legacy_id, ""),
                        quantity=difference,
                        status="needs_review",
                        notes=(
                            f"{difference} tube(s) présent(s) dans la liste latérale "
                            "mais pas dans la grille ; à vérifier avant de considérer "
                            "le stock comme complet."
                        ),
                        source_metadata={"cell": f"D{row}:F{row}"},
                    )
                )
                warnings.append(
                    f"Boîte {box_number}, ID {legacy_id} : grille {grid_quantity}, "
                    f"liste {side_quantity}."
                )
            elif difference < 0:
                warnings.append(
                    f"Boîte {box_number}, ID {legacy_id} : grille {grid_quantity}, "
                    f"liste {side_quantity}."
                )

    return items, warnings


def header_map(ws, row):
    return {
        normalize_key(cell.value): cell.column
        for cell in ws[row]
        if cell.value is not None and normalize_key(cell.value)
    }


def parse_orders_cg(workbook):
    groups = OrderedDict()
    warnings = []
    for year in (2023, 2024, 2025, 2026):
        name = str(year)
        if name not in workbook.sheetnames:
            continue
        ws = workbook[name]
        header_row = next(
            (
                row
                for row in range(1, ws.max_row + 1)
                if normalize_key(ws.cell(row, 1).value) == normalize_key("Commandé par")
            ),
            None,
        )
        if not header_row:
            warnings.append(f"Feuille {year} : en-tête de commande introuvable.")
            continue
        headers = header_map(ws, header_row)

        def column(*names, headers=headers):
            for candidate in names:
                key = normalize_key(candidate)
                if key in headers:
                    return headers[key]
            return None

        columns = {
            "user": column("Commandé par"),
            "code": column("Code Labo"),
            "number": column("N° commande"),
            "supplier": column("Fournisseur"),
            "product": column("Produits"),
            "price": column("Prix") if year != 2023 else None,
            "ordered": column("Commandé le"),
            "received": column("Reçu le"),
            "notes": column("Remarques"),
            "grant": column("Budget"),
            "expense": column("Type de dépense", "Catégorie de dépense"),
        }

        def value(row, key, multiline=False, *, ws=ws, columns=columns):
            column_index = columns.get(key)
            if not column_index:
                return ""
            raw = ws.cell(row, column_index).value
            return multiline_text(raw) if multiline else clean_text(raw)

        for row in range(header_row + 1, ws.max_row + 1):
            ordered_by = value(row, "user")
            if not is_cg_user(ordered_by):
                continue
            product = value(row, "product", multiline=True)
            if not product:
                continue
            code = value(row, "code")
            number = value(row, "number")
            supplier = value(row, "supplier")
            raw_expense_category = value(row, "expense")
            try:
                expense_category = parse_expense_category(raw_expense_category)
                expense_category_error = False
            except ValueError:
                expense_category = ""
                expense_category_error = True
            group_key = (year, code, number, supplier)
            if not code and not number:
                group_key = (*group_key, row)
            if group_key not in groups:
                groups[group_key] = {
                    "row": row,
                    "data": {
                        "lab_code": code,
                        "year": year,
                        "order_number": number,
                        "ordered_by": ordered_by,
                        "supplier": supplier,
                        "ordered_on": iso_date(value(row, "ordered")),
                        "received_on": iso_date(value(row, "received")),
                        "status": "received" if value(row, "received") else "ordered",
                        "declared_total": decimal_string(value(row, "price")),
                        "notes": value(row, "notes", multiline=True),
                        "grant_reference": value(row, "grant"),
                        "expense_category": expense_category,
                        "source_expense_category": raw_expense_category,
                        "expense_category_error": expense_category_error,
                        "lines": [],
                        "admin_info": {},
                    },
                }
            group = groups[group_key]
            data = group["data"]
            if raw_expense_category:
                previous_raw = data["source_expense_category"]
                if not previous_raw:
                    data["source_expense_category"] = raw_expense_category
                    data["expense_category"] = expense_category
                    data["expense_category_error"] = expense_category_error
                elif (
                    expense_category_error
                    or data["expense_category_error"]
                    or expense_category != data["expense_category"]
                ):
                    data["expense_category"] = ""
                    data["expense_category_error"] = True
                    data["source_expense_category"] = " | ".join(
                        dict.fromkeys((previous_raw, raw_expense_category))
                    )
            new_total = decimal_string(value(row, "price"))
            if new_total and data["declared_total"] and new_total != data["declared_total"]:
                warnings.append(
                    f"{year} {code or number} : montants différents "
                    f"({data['declared_total']} / {new_total})."
                )
                data["declared_total"] = ""
            elif new_total and not data["declared_total"]:
                data["declared_total"] = new_total
            for product_name in split_product_lines(product):
                data["lines"].append(
                    {
                        "product_name": product_name,
                        "quantity": "",
                        "supplier_ref": "",
                        "catalog_url": "",
                        "unit_price": None,
                        "total_price": None,
                        "source_row": row,
                        "notes": "",
                        "catalog_source_key": "",
                    }
                )

    items = []
    for (year, code, number, supplier, *_), group in groups.items():
        data = group["data"]
        source_key = hashed_key("orders_cg", year, code, number, supplier)
        items.append(ImportItem("order", source_key, group["row"], data))
    return items, warnings


def extract_identifier(text, label):
    match = re.search(rf"{label}\s*[:#]?\s*([A-Z0-9]+)", text or "", re.I)
    return match.group(1) if match else ""


def parse_order_admin(workbook):
    ws = worksheet(workbook, "Feuille 1")
    items = []
    warnings = []
    for row in range(4, ws.max_row + 1):
        name = multiline_text(ws.cell(row, 1).value)
        ordered_by = clean_text(ws.cell(row, 7).value)
        if not name or not is_cg_user(ordered_by):
            continue
        supplier = clean_text(ws.cell(row, 3).value)
        reference = legacy_number(ws.cell(row, 4).value)
        total = decimal_string(ws.cell(row, 6).value)
        billing = multiline_text(ws.cell(row, 11).value)
        shipping = multiline_text(ws.cell(row, 12).value)
        data = {
            "lab_code": "",
            "year": None,
            "order_number": "",
            "ordered_by": ordered_by,
            "supplier": supplier,
            "ordered_on": None,
            "received_on": None,
            "status": clean_text(ws.cell(row, 10).value) or "unknown",
            "declared_total": total,
            "notes": multiline_text(ws.cell(row, 9).value),
            "grant_reference": "",
            "expense_category": "",
            "source_expense_category": "",
            "expense_category_error": False,
            "lines": [
                {
                    "product_name": name,
                    "quantity": clean_text(ws.cell(row, 5).value),
                    "supplier_ref": reference,
                    "catalog_url": clean_text(ws.cell(row, 2).value),
                    "unit_price": None,
                    "total_price": total,
                    "source_row": row,
                    "notes": clean_text(ws.cell(row, 8).value),
                    "catalog_source_key": "",
                }
            ],
            "admin_info": {
                "billing_name": "",
                "billing_address": billing,
                "billing_vat": extract_identifier(billing, "VAT NUMBER"),
                "billing_siret": extract_identifier(billing, "SIRET"),
                "shipping_name": "",
                "shipping_address": shipping,
                "notes": "",
            },
        }
        if not data["ordered_on"]:
            warnings.append(f"Ligne {row} : aucune date de commande dans le fichier source.")
        items.append(
            ImportItem(
                "order",
                hashed_key("order_admin", name, supplier, reference),
                row,
                data,
            )
        )
    return items, warnings


CORRECTION_OPTIONAL_FIELDS = {
    "aliases": multiline_text,
    "category": clean_text,
    "supplier": clean_text,
    "supplier_ref": clean_text,
    "manufacturer": clean_text,
    "manufacturer_ref": clean_text,
    "catalog_url": clean_text,
    "benchling_url": clean_text,
    "legacy_location": clean_text,
    "notes": multiline_text,
}
CORRECTION_CLEARABLE_FIELDS = set(CORRECTION_OPTIONAL_FIELDS)


def correction_list(value):
    return [part for part in re.split(r"[\s,;]+", multiline_text(value)) if part]


def parse_catalog_corrections(workbook):
    ws = worksheet(workbook, CORRECTION_SHEET)
    headers = {}
    for column in range(1, ws.max_column + 1):
        header = clean_text(ws.cell(1, column).value)
        if not header:
            continue
        if header in headers:
            raise ValueError(f"Colonne dupliquée dans « {CORRECTION_SHEET} » : {header}.")
        headers[header] = column
    missing = {"id", "entry_type", "name"} - set(headers)
    if missing:
        raise ValueError("Colonnes obligatoires manquantes : " + ", ".join(sorted(missing)) + ".")

    def raw(row, header):
        column = headers.get(header)
        return ws.cell(row, column).value if column else None

    items = []
    for row in range(2, ws.max_row + 1):
        if not any(clean_text(ws.cell(row, column).value) for column in headers.values()):
            continue
        errors = []
        target_id = clean_text(raw(row, "id"))
        if not target_id:
            errors.append("UUID Lab obligatoire manquant.")
        else:
            try:
                target_id = str(uuid.UUID(target_id))
            except (ValueError, AttributeError):
                errors.append("UUID Lab invalide.")
        entry_type = clean_text(raw(row, "entry_type"))
        if entry_type not in ENTRY_TYPES:
            errors.append("Type de fiche inconnu.")
        name = clean_text(raw(row, "name"))
        if not name:
            errors.append("Nom obligatoire manquant.")
        data = catalog_data(entry_type, name)
        data["correction_profile"] = CORRECTION_PROFILE
        data["correction_target_id"] = target_id
        for field_name, cleaner in CORRECTION_OPTIONAL_FIELDS.items():
            value = cleaner(raw(row, field_name))
            if value:
                data[field_name] = value
        raw_attributes = clean_text(raw(row, "attributes_json"))
        attributes = {}
        if raw_attributes:
            try:
                attributes = json.loads(raw_attributes)
                if not isinstance(attributes, dict):
                    raise ValueError("attributes_json doit être un objet JSON.")
            except (json.JSONDecodeError, ValueError) as error:
                errors.append(f"attributes_json invalide : {error}")
                attributes = {}
        for key, value in list(attributes.items()):
            if not clean_text(key) or isinstance(value, dict | list):
                errors.append("Attribut JSON invalide : " + clean_text(key) + ".")
                attributes.pop(key, None)
            elif isinstance(value, str):
                attributes[key] = clean_text(value)
        data["attributes"] = {
            key: value for key, value in attributes.items() if value not in (None, "", [])
        }
        clear_fields = correction_list(raw(row, "clear_fields"))
        clear_attributes = correction_list(raw(row, "clear_attributes"))
        unknown_clear = set(clear_fields) - CORRECTION_CLEARABLE_FIELDS
        if unknown_clear:
            errors.append(
                "Effacement de champ interdit : " + ", ".join(sorted(unknown_clear)) + "."
            )
        for field_name in set(clear_fields) & set(CORRECTION_OPTIONAL_FIELDS):
            if data.get(field_name):
                errors.append(f"Champ {field_name} à la fois modifié et effacé.")
        for key in clear_attributes:
            if key in data["attributes"]:
                errors.append(f"Attribut {key} à la fois modifié et effacé.")
        data["clear_fields"] = sorted(set(clear_fields))
        data["clear_attributes"] = sorted(set(clear_attributes))
        if errors:
            data["correction_error"] = " ".join(dict.fromkeys(errors))
        items.append(
            ImportItem(
                "catalog_entry",
                hashed_key(CORRECTION_PROFILE, row, target_id),
                row,
                data,
                data.get("correction_error", ""),
            )
        )
    return items, []


PARSERS = {
    CORRECTION_PROFILE: parse_catalog_corrections,
    "products_cg": parse_products_cg,
    "antibodies": parse_antibodies,
    "plasmids": parse_plasmids,
    "cell_lines": parse_cell_lines,
    "orders_cg": parse_orders_cg,
    "order_admin": parse_order_admin,
}


def parse_import(profile, path):
    if profile not in PARSERS:
        raise ValueError("Profil d’import inconnu.")
    try:
        workbook = load_workbook(Path(path), data_only=True, read_only=False)
    except Exception as error:
        raise ValueError(f"Classeur Excel illisible : {error}") from error
    items, warnings = PARSERS[profile](workbook)
    if not items:
        raise ValueError("Aucune ligne exploitable trouvée avec ce profil.")
    for item in items:
        if profile == CORRECTION_PROFILE:
            item.source_sheet = CORRECTION_SHEET
        elif profile == "products_cg":
            item.source_sheet = "Produits CG"
        elif profile == "antibodies":
            item.source_sheet = "Antibodies"
        elif profile == "plasmids":
            item.source_sheet = "Feuil1"
        elif profile == "order_admin":
            item.source_sheet = "Feuille 1"
        elif profile == "orders_cg":
            item.source_sheet = str(item.data.get("year") or "")
        elif profile == "cell_lines":
            if item.target_type == "catalog_entry":
                item.source_sheet = "Cell lines"
            elif item.target_type == "protocol":
                item.source_sheet = "Media"
            else:
                item.source_sheet = "-80°C"
    return items, warnings
