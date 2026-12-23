OPENAPI_DOCUMENT = {
    "openapi": "3.1.0",
    "info": {
        "title": "Lab — API agent interne",
        "version": "1.0.0",
        "description": (
            "API à périmètre réduit pour lab-data-steward. Les commandes, grants, "
            "informations administratives et séquences ne sont pas exposés."
        ),
    },
    "servers": [{"url": "/api/v1"}],
    "security": [{"bearerAuth": []}],
    "tags": [{"name": "agent", "description": "Lecture et imports prévalidés"}],
    "components": {
        "securitySchemes": {
            "bearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "description": "Jeton personnel Lab, révocable depuis le compte utilisateur.",
            }
        },
        "parameters": {
            "query": {
                "name": "q",
                "in": "query",
                "required": False,
                "schema": {"type": "string", "maxLength": 255},
            },
            "limit": {
                "name": "limit",
                "in": "query",
                "required": False,
                "schema": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "batch_id": {
                "name": "batch_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        },
        "schemas": {
            "Error": {
                "type": "object",
                "required": ["error"],
                "properties": {
                    "error": {
                        "type": "object",
                        "required": ["code", "message"],
                        "properties": {
                            "code": {"type": "string"},
                            "message": {"type": "string"},
                        },
                    }
                },
            },
            "CatalogEntry": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "source_key": {"type": ["string", "null"]},
                    "entry_type": {
                        "type": "string",
                        "enum": ["product", "antibody", "plasmid", "cell_line"],
                    },
                    "name": {"type": "string"},
                    "supplier": {"type": "string"},
                    "supplier_ref": {"type": "string"},
                    "catalog_url": {"type": "string"},
                    "benchling_url": {"type": "string"},
                    "legacy_location": {"type": "string"},
                    "notes": {"type": "string"},
                    "attributes": {"type": "object", "additionalProperties": True},
                },
            },
            "Protocol": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "source_key": {"type": ["string", "null"]},
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "version": {"type": "integer", "minimum": 1},
                    "entry_ids": {"type": "array", "items": {"type": "string"}},
                    "entry_names": {"type": "array", "items": {"type": "string"}},
                },
            },
            "StorageLocation": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "source_key": {"type": ["string", "null"]},
                    "name": {"type": "string"},
                    "full_name": {"type": "string"},
                    "location_type": {"type": "string"},
                    "parent_id": {"type": ["string", "null"]},
                    "temperature": {"type": "string"},
                    "format": {"type": "string"},
                },
            },
            "PhysicalUnit": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "source_key": {"type": ["string", "null"]},
                    "catalog_entry_id": {"type": ["string", "null"]},
                    "catalog_entry_name": {"type": "string"},
                    "storage_location_id": {"type": ["string", "null"]},
                    "location_path": {"type": "string"},
                    "position": {"type": "string"},
                    "quantity": {"type": "integer"},
                    "status": {"type": "string"},
                },
            },
            "AgentItem": {
                "type": "object",
                "required": ["target_type", "data"],
                "properties": {
                    "target_type": {
                        "type": "string",
                        "enum": [
                            "catalog_entry",
                            "storage_location",
                            "physical_unit",
                            "protocol",
                        ],
                    },
                    "source_key": {
                        "type": "string",
                        "maxLength": 255,
                        "description": (
                            "Clé stable retournée par une recherche. Pour un nouveau protocole, "
                            "laisser vide : le serveur attribue la version suivante."
                        ),
                    },
                    "data": {
                        "type": "object",
                        "additionalProperties": True,
                        "description": (
                            "catalog_entry : entry_type, name, aliases, category, supplier, "
                            "supplier_ref, manufacturer, manufacturer_ref, catalog_url, "
                            "benchling_url, legacy_location, notes, attributes. "
                            "storage_location : name, location_type, parent_source_key, parent_id, "
                            "temperature, format, notes. physical_unit : parent_source_key ou "
                            "catalog_entry_id obligatoire, location_source_key ou "
                            "storage_location_id, label, legacy_name, position, lot, quantity, "
                            "unit, expiry_date, status, legacy_location, notes ; lignées "
                            "uniquement. protocol : title, content et entry_ids ou entry_names ; "
                            "la version est calculée par le serveur. Les champs vides n’effacent "
                            "pas une "
                            "valeur existante. Les attributs source_orders, last_order et "
                            "sequencing_* sont refusés."
                        ),
                    },
                },
            },
            "PreviewRequest": {
                "type": "object",
                "required": ["idempotency_key", "items"],
                "properties": {
                    "idempotency_key": {"type": "string", "minLength": 1, "maxLength": 255},
                    "items": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 100,
                        "items": {"$ref": "#/components/schemas/AgentItem"},
                    },
                },
            },
            "ImportRow": {
                "type": "object",
                "properties": {
                    "row_number": {"type": "integer"},
                    "action": {
                        "type": "string",
                        "enum": ["create", "update", "conflict"],
                    },
                    "target_type": {"type": "string"},
                    "target_id": {"type": ["string", "null"]},
                    "source_key": {"type": "string"},
                    "display_name": {"type": "string"},
                    "message": {"type": "string"},
                    "data": {"type": "object", "additionalProperties": True},
                },
            },
            "ImportBatch": {
                "type": "object",
                "required": ["id", "status", "preview_digest", "rows"],
                "properties": {
                    "id": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["pending", "confirmed", "rejected", "failed"],
                    },
                    "preview_digest": {"type": "string", "minLength": 64, "maxLength": 64},
                    "summary": {"type": "object", "additionalProperties": {"type": "integer"}},
                    "warnings": {"type": "array", "items": {"type": "string"}},
                    "rows": {
                        "type": "array",
                        "items": {"$ref": "#/components/schemas/ImportRow"},
                    },
                },
            },
            "ConfirmRequest": {
                "type": "object",
                "required": ["batch_id", "preview_digest", "approve", "idempotency_key"],
                "properties": {
                    "batch_id": {"type": "string"},
                    "preview_digest": {
                        "type": "string",
                        "minLength": 64,
                        "maxLength": 64,
                        "description": "Valeur exacte retournée par la prévisualisation relue.",
                    },
                    "approve": {
                        "type": "boolean",
                        "const": True,
                        "description": "True uniquement après approbation humaine explicite.",
                    },
                    "allow_conflicts": {
                        "type": "boolean",
                        "default": False,
                        "description": (
                            "True uniquement si la personne a explicitement accepté que les "
                            "lignes en conflit soient ignorées."
                        ),
                    },
                    "idempotency_key": {"type": "string", "minLength": 1, "maxLength": 255},
                },
            },
        },
    },
    "paths": {
        "/catalog_entries": {
            "get": {
                "operationId": "search_catalog_entries",
                "tags": ["agent"],
                "summary": "Rechercher des fiches catalogue sans données de commande ni séquençage",
                "parameters": [
                    {"$ref": "#/components/parameters/query"},
                    {"$ref": "#/components/parameters/limit"},
                    {
                        "name": "entry_type",
                        "in": "query",
                        "required": False,
                        "schema": {
                            "type": "string",
                            "enum": ["product", "antibody", "plasmid", "cell_line"],
                        },
                    },
                ],
                "responses": {
                    "200": {
                        "description": "Fiches trouvées",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "items": {
                                            "type": "array",
                                            "items": {"$ref": "#/components/schemas/CatalogEntry"},
                                        }
                                    },
                                }
                            }
                        },
                    },
                    "401": {"$ref": "#/components/responses/Unauthorized"},
                },
            }
        },
        "/protocols": {
            "get": {
                "operationId": "search_protocols",
                "tags": ["agent"],
                "summary": "Rechercher des protocoles et leurs versions",
                "parameters": [
                    {"$ref": "#/components/parameters/query"},
                    {"$ref": "#/components/parameters/limit"},
                ],
                "responses": {"200": {"description": "Protocoles trouvés"}},
            }
        },
        "/storage_locations": {
            "get": {
                "operationId": "search_storage_locations",
                "tags": ["agent"],
                "summary": "Rechercher des emplacements existants",
                "parameters": [
                    {"$ref": "#/components/parameters/query"},
                    {"$ref": "#/components/parameters/limit"},
                ],
                "responses": {"200": {"description": "Emplacements trouvés"}},
            }
        },
        "/physical_units": {
            "get": {
                "operationId": "search_physical_units",
                "tags": ["agent"],
                "summary": "Rechercher des tubes de lignées cellulaires",
                "parameters": [
                    {"$ref": "#/components/parameters/query"},
                    {"$ref": "#/components/parameters/limit"},
                    {
                        "name": "entry_id",
                        "in": "query",
                        "required": False,
                        "schema": {"type": "string"},
                    },
                ],
                "responses": {"200": {"description": "Tubes trouvés"}},
            }
        },
        "/agent/imports/preview": {
            "post": {
                "operationId": "preview_agent_import",
                "tags": ["agent"],
                "summary": "Créer une prévisualisation sans modifier les données métier",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/PreviewRequest"}
                        }
                    },
                },
                "responses": {
                    "201": {
                        "description": "Prévisualisation à faire relire par la personne",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ImportBatch"}
                            }
                        },
                    },
                    "400": {"$ref": "#/components/responses/BadRequest"},
                },
            }
        },
        "/agent/imports/{batch_id}": {
            "get": {
                "operationId": "get_agent_import",
                "tags": ["agent"],
                "summary": "Relire une prévisualisation dont on est propriétaire",
                "parameters": [{"$ref": "#/components/parameters/batch_id"}],
                "responses": {
                    "200": {
                        "description": "État actuel du lot",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ImportBatch"}
                            }
                        },
                    }
                },
            }
        },
        "/agent/imports/confirm": {
            "post": {
                "operationId": "confirm_agent_import",
                "tags": ["agent"],
                "summary": "Appliquer un lot après approbation humaine explicite",
                "description": (
                    "Ne jamais appeler directement après preview dans le même tour. "
                    "Présenter les créations, modifications, conflits et avertissements, "
                    "attendre un message d’approbation, puis reprendre le digest exact."
                ),
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/ConfirmRequest"}
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "Lot confirmé ou résultat idempotent déjà confirmé",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ImportBatch"}
                            }
                        },
                    },
                    "409": {"description": "Digest invalide, conflit ou échec transactionnel"},
                },
            }
        },
    },
}

OPENAPI_DOCUMENT["components"]["responses"] = {
    "Unauthorized": {
        "description": "Jeton absent, invalide ou révoqué",
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
    },
    "BadRequest": {
        "description": "Requête invalide",
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
    },
}
