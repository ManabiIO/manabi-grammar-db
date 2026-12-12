#!/usr/bin/env python3
from __future__ import annotations
import sys
from content import ROOT, public_catalog
from schema_contract import check_row_schema


def main() -> int:
    try:
        check_row_schema()
        public_catalog(ROOT)
    except (OSError, ValueError) as error:
        print(f"::error::{error}")
        return 1
    from validate_meaning_evidence import validate as validate_meaning_evidence

    errors = validate_meaning_evidence()
    if errors:
        for error in errors:
            print(f"::error::{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
