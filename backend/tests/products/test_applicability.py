"""Fields that cannot apply are not reported missing, in validation or the audit alike."""

from app.products.applicability import applies, coverage
from app.products.contract import example_record
from app.products.format_contract import canonical_param
from app.products.schema import CATEGORIES
from app.products.values import parse


def test_a_unit_with_a_digit_reads_as_the_schema_unit():
    spec = CATEGORIES["fan"]["fields"]["max_pressure"]
    for raw in ("1.66 mmH2O", "1.66mmH2O"):
        assert parse(spec, raw) == {"items": [{"value": 1.66, "unit": "mmH2O"}]}
        assert canonical_param("fan", "최대풍압", raw) == "1.66 mmH2O"


def cooler(cooling_type):
    record = example_record("cpu_cooler")
    record["fields"]["cooling_type"] = {"value": cooling_type, "source_ids": ["s1"]}
    return record


def test_an_air_cooler_is_not_asked_for_a_radiator():
    assert not applies("cpu_cooler", "radiator_size", cooler("air")["fields"])
    assert "라디에이터크기" not in coverage(cooler("air"))["recommended"]
    assert "라디에이터크기" in coverage(cooler("aio"))["recommended"]
    # Without the deciding fact the field still applies.
    assert applies("cpu_cooler", "radiator_size", {})


def ssd(interface, form_factor="M.2 2280"):
    record = example_record("ssd")
    record["fields"].update(
        {
            "interface": {"value": interface, "source_ids": ["s1"]},
            "form_factor": {"value": form_factor, "source_ids": ["s1"]},
        }
    )
    return record


def test_a_sata_drive_is_not_asked_for_a_protocol_or_heatsink():
    sata = coverage(ssd("SATA 6 Gb/s", "2.5인치"))
    assert "프로토콜" not in sata["core"] and "방열판 여부" not in sata["recommended"]
    nvme = coverage(ssd("PCIe 4.0 x4"))
    assert "프로토콜" in nvme["core"] and "방열판 여부" in nvme["recommended"]


def test_coverage_names_rows_and_counts_not_applicable_as_stated():
    record = ssd("PCIe 4.0 x4")
    gaps = coverage(record)
    assert "용량" not in gaps["core"]  # the example record states a capacity
    assert "읽기/쓰기 속도" in gaps["recommended"]  # read_speed is filed under its row
    record["fields"]["heatsink"] = {"state": "not_applicable", "source_ids": ["s1"]}
    record["fields"]["controller"] = {"state": "unknown"}
    gaps = coverage(record)
    assert "방열판 여부" not in gaps["recommended"]
    assert "컨트롤러" in gaps["recommended"]
