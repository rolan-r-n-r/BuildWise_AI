"""Parity contract between legacy T1-T4 typology catalogs and ONTOLOGY.

All 37 room entries must exist in ONTOLOGY; T3 and T4 must match numerically
with zero drift. Known historical differences in T1/T2 are pinned explicitly so
any future unintended divergence fails loudly.
"""

import pytest

from app.services.floorplan.ontology import ONTOLOGY
from app.services.floorplan.typologies.apartment import T2_CATALOG
from app.services.floorplan.typologies.commercial_complex import T3_CATALOG
from app.services.floorplan.typologies.single_family import T1_CATALOG
from app.services.floorplan.typologies.warehouse import T4_CATALOG

CATALOGS = [
    ("T1", T1_CATALOG),
    ("T2", T2_CATALOG),
    ("T3", T3_CATALOG),
    ("T4", T4_CATALOG),
]

# Pinned known numeric differences (catalog_val vs ontology_val).
KNOWN_NUMERIC_DRIFT = {
    ("T1", "puja", "min_area_sqm"): (3.0, 3.24),
    ("T1", "study", "max_aspect_ratio"): (1.6, 2.0),
    ("T1", "utility", "max_aspect_ratio"): (2.0, 2.1),
    ("T2", "unit_kitchen", "max_aspect_ratio"): (1.8, 1.9),
}


@pytest.mark.parametrize("label,catalog", CATALOGS)
def test_every_catalog_entry_exists_in_ontology(label, catalog):
    missing = [key for key in catalog if ONTOLOGY.get_space(key) is None]
    assert missing == [], f"{label}_CATALOG has entries missing from ONTOLOGY: {missing}"


@pytest.mark.parametrize("label,catalog", CATALOGS)
def test_catalog_numeric_specs_match_ontology_or_pinned_drift(label, catalog):
    unexpected = []
    for key, spec in catalog.items():
        ont = ONTOLOGY.get_space(key)
        assert ont is not None
        for field in ("min_area_sqm", "min_width_m", "max_aspect_ratio"):
            cv = spec.get(field)
            ov = getattr(ont, field, None)
            if cv is None or ov is None or abs(float(cv) - float(ov)) <= 0.01:
                continue
            pin = KNOWN_NUMERIC_DRIFT.get((label, key, field))
            if pin != (float(cv), float(ov)):
                unexpected.append(((label, key, field), (float(cv), float(ov)), pin))
    assert unexpected == [], f"Unexpected catalog/ONTOLOGY numeric drift: {unexpected}"
