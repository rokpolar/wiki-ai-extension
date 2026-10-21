"""Verify arithmetic only; this does not verify manufacturer claims or assembly assumptions."""

from decimal import Decimal


def pointer(record, path):
    if not path.startswith(("/fields/", "/configurations/", "/revisions/")):
        raise ValueError("입력은 fields/configurations/revisions JSON pointer여야 합니다.")
    value = record
    for part in path.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        value = value[int(part)] if isinstance(value, list) else value[part]
    if not isinstance(value, dict) or value.get("state"):
        raise ValueError("계산 입력은 확인된 사실 객체여야 합니다.")
    return value


def check_derivation(record, value, path, stack=()):
    origin, rule = value.get("value_origin"), value.get("derivation")
    if origin != "calculated" and not rule:
        return None
    try:
        if origin != "calculated" or not rule:
            raise ValueError("계산값에는 value_origin=calculated와 derivation이 모두 필요합니다.")
        if path in stack:
            raise ValueError("순환 계산 근거입니다.")
        inputs = [pointer(record, p) for p in rule["inputs"]]
        for p, item in zip(rule["inputs"], inputs, strict=True):
            if p.startswith("/revisions/") and p.split("/")[2] != (
                path.split("/")[2] if path.startswith("/revisions/") else None
            ):
                raise ValueError("다른 버전의 사양을 계산에 섞을 수 없습니다.")
            issue = check_derivation(record, item, p, (*stack, path))
            if issue:
                raise ValueError(issue["message"])
        source_ids = {s for item in inputs for s in item.get("source_ids", [])}
        if not source_ids or not source_ids <= set(value.get("source_ids", [])):
            raise ValueError("계산 결과가 모든 입력 출처를 참조해야 합니다.")
        op = rule["operation"]
        if op == "sum":
            if len(inputs) < 2 or any(item.get("unit") != value.get("unit") for item in inputs):
                raise ValueError("합산에는 같은 단위의 입력 둘 이상이 필요합니다.")
            expected = sum(Decimal(str(item["value"])) for item in inputs)
        elif op == "box_volume":
            if len(inputs) != 1 or inputs[0].get("unit") != "mm" or value.get("unit") != "L":
                raise ValueError("box_volume은 mm 치수 한 개에서 L 부피를 계산합니다.")
            axes = inputs[0]["axes"]
            expected = Decimal(1)
            for axis in ("W", "D", "H"):
                expected *= Decimal(str(axes[axis]))
            expected /= Decimal(1000000)
        else:
            units = {
                "mm": ("length", "1"),
                "cm": ("length", "10"),
                "m": ("length", "1000"),
                "in": ("length", "25.4"),
                "inch": ("length", "25.4"),
                "MHz": ("frequency", "1"),
                "GHz": ("frequency", "1000"),
                "MB": ("capacity", "1"),
                "GB": ("capacity", "1000"),
                "TB": ("capacity", "1000000"),
            }
            if len(inputs) != 1:
                raise ValueError("단위 변환 입력은 하나여야 합니다.")
            before, after = units[inputs[0]["unit"]], units[value["unit"]]
            if before[0] != after[0]:
                raise ValueError("서로 다른 물리량은 단위 변환할 수 없습니다.")
            expected = Decimal(str(inputs[0]["value"])) * Decimal(before[1]) / Decimal(after[1])
        actual = Decimal(str(value["value"]))
        if not expected.is_finite() or abs(expected - actual) > max(
            abs(expected), Decimal(1)
        ) * Decimal("1e-9"):
            raise ValueError("기록된 계산값이 입력과 수식에 일치하지 않습니다.")
        return None
    except (ValueError, KeyError, TypeError, ArithmeticError, RecursionError) as exc:
        return {
            "code": "invalid_derivation",
            "path": path,
            "expected": "valid supported arithmetic with sourced inputs",
            "message": str(exc),
        }
