#!/usr/bin/env python3
from __future__ import annotations
import sys
from content import ROOT, load_registry, public_catalog
from schema_contract import check_row_schema


def main() -> int:
    try:
        check_row_schema()
        registry = load_registry(ROOT / "references/registry.json")
        rows, relationships = public_catalog(ROOT)
    except (OSError, ValueError) as error:
        print(f"::error::{error}")
        return 1
    from audit_citations import audit_citations

    errors, _report = audit_citations(ROOT, registry=registry, rows=rows, relationships=relationships)
    if errors:
        for error in errors:
            print(f"::error::{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
