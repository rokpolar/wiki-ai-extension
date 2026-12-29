"""Wiki-driven case colorway & fixed-part appearance extractor.

2-stage hybrid pipeline:
  1. Fast deterministic rule parser over SFFWiki Case infobox fields / wikitext.
  2. Optional 1-time lightweight LLM analysis (Gemini Flash-Lite / OpenAI mini)
     cached in SQLite by `(case_id, sha256(source_text))` so runtime latency and
     ongoing API cost stay effectively zero.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Literal, Optional, cast

import httpx

from ..domain.models import (
    CaseAppearanceProfile,
    CaseFinishSpec,
    CaseFixedPartSpec,
    LedProfileSpec,
)

log = logging.getLogger(__name__)

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# Calibrated PBR presets for common SFF case official retail finishes
KNOWN_FINISH_PRESETS: dict[str, dict[str, Any]] = {
    "obsidian": {
        "id": "obsidian",
        "label": "Black",
        "swatchHex": "#232730",
        "albedoHex": "#282d36",
        "secondaryHex": "#1e2229",
        "railHex": "#383e48",
        "metalness": 0.78,
        "roughness": 0.31,
        "isTwoTone": False,
    },
    "silver": {
        "id": "silver",
        "label": "Silver",
        "swatchHex": "#cfd4dc",
        "albedoHex": "#d3d8e0",
        "secondaryHex": "#bcc3cd",
        "railHex": "#9fa8b5",
        "metalness": 0.85,
        "roughness": 0.26,
        "isTwoTone": False,
    },
    "titanium": {
        "id": "titanium",
        "label": "Titanium",
        "swatchHex": "#7d828c",
        "albedoHex": "#828791",
        "secondaryHex": "#6d727c",
        "railHex": "#595f6a",
        "metalness": 0.83,
        "roughness": 0.29,
        "isTwoTone": False,
    },
    "e-white": {
        "id": "e-white",
        "label": "E-White",
        "swatchHex": "#eceef2",
        "albedoHex": "#e7eaef",
        "secondaryHex": "#d7dce3",
        "railHex": "#b7bec8",
        "metalness": 0.14,
        "roughness": 0.36,
        "isTwoTone": False,
    },
    "two-tone": {
        "id": "two-tone",
        "label": "Two-Tone (Silver/Black)",
        "swatchHex": "#dfe4eb",
        "albedoHex": "#dfe4eb",
        "secondaryHex": "#242931",
        "railHex": "#373d47",
        "metalness": 0.80,
        "roughness": 0.29,
        "isTwoTone": True,
    },
    "gunmetal": {
        "id": "gunmetal",
        "label": "Gunmetal",
        "swatchHex": "#4b5059",
        "albedoHex": "#505660",
        "secondaryHex": "#3c414a",
        "railHex": "#353942",
        "metalness": 0.82,
        "roughness": 0.30,
        "isTwoTone": False,
    },
    "jade": {
        "id": "jade",
        "label": "Jade",
        "swatchHex": "#4d675c",
        "albedoHex": "#506b60",
        "secondaryHex": "#3c5249",
        "railHex": "#34463f",
        "metalness": 0.72,
        "roughness": 0.32,
        "isTwoTone": False,
    },
    "midnight": {
        "id": "midnight",
        "label": "Midnight Blue",
        "swatchHex": "#2c394d",
        "albedoHex": "#303e54",
        "secondaryHex": "#232e3f",
        "railHex": "#2a3342",
        "metalness": 0.78,
        "roughness": 0.31,
        "isTwoTone": False,
    },
}

# https://hyte.com/ko/store/y70/cs-hyte-y70-ww
# Official swatches and approximate powder coat albedos from the gallery.
# The two-tone editions use a dark tray, floor and rear frame.
_Y70_FINISHES = (
    ("snow-white", "Snow White", "#e5e5e5", "#eeeeef", "#eeeeef"),
    ("panda", "Panda", "#ffffff", "#eeeeef", "#25262a"),
    ("pitch-black", "Pitch Black", "#0d0d0d", "#26272a", "#26272a"),
    ("black-cherry", "Black Cherry", "#d00000", "#b9181e", "#25262a"),
    ("matcha", "Matcha", "#a6c169", "#c6df87", "#c6df87"),
    ("strawberry-milk", "Strawberry Milk", "#f88fa2", "#f2afbf", "#f2afbf"),
    ("taro-milk", "Taro Milk", "#6c68c4", "#9890dd", "#9890dd"),
    ("blueberry-milk", "Blueberry Milk", "#3f9de2", "#329dd3", "#329dd3"),
)


def _y70_appearance(wiki_title: Optional[str]) -> CaseAppearanceProfile:
    return CaseAppearanceProfile(
        caseId="hyte-y70", wikiTitle=wiki_title, source="seed",
        finishes=[
            CaseFinishSpec(
                id=slug, label=label, swatchHex=swatch, albedoHex=shell,
                secondaryHex=frame, railHex=frame, isTwoTone=shell != frame,
                metalness=0.24, roughness=0.46,
            )
            for slug, label, swatch, shell, frame in _Y70_FINISHES
        ],
    )


# Ordered token matchers (most specific first)
_FINISH_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("two-tone", re.compile(r"투톤|two[\s\-]?tone", re.IGNORECASE)),
    ("e-white", re.compile(r"e[\s\-]?white|화이트|white|스노우|snow|화이트\s*코팅", re.IGNORECASE)),
    ("titanium", re.compile(r"티타늄|titanium|그레이|gr[ae]y|스페이스\s*그레이", re.IGNORECASE)),
    ("gunmetal", re.compile(r"건메탈|gunmetal|그래파이트|graphite|브론즈|bronze", re.IGNORECASE)),
    ("silver", re.compile(r"실버|silver|프로스트|frost", re.IGNORECASE)),
    ("obsidian", re.compile(r"블랙|black|옵시디언|obsidian|카본|carbon", re.IGNORECASE)),
    ("jade", re.compile(r"제이드|jade|그린|green", re.IGNORECASE)),
    ("midnight", re.compile(r"미드나잇|midnight|네이비|navy|블루|blue", re.IGNORECASE)),
]

_FIXED_SIDE_MESH_BLACK_RE = re.compile(
    r"(?:측면|옆면|사이드)\s*(?:메쉬|메시|타공).*?(?:블랙|검정|검은색|고정)"
    r"|(?:side\s*mesh).*?(?:black|fixed)",
    re.IGNORECASE | re.DOTALL,
)
_FIXED_WOOD_FRONT_RE = re.compile(
    r"(?:전면|프론트).*?(?:월넛|우드|원목|walnut|wood)",
    re.IGNORECASE | re.DOTALL,
)


def _valid_hex(value: Any, fallback: str) -> str:
    if isinstance(value, str) and _HEX_RE.fullmatch(value.strip()):
        return value.strip().lower()
    return fallback


def extract_appearance_rules(
    case_id: str,
    wiki_title: Optional[str] = None,
    color_text: str = "",
    description_text: str = "",
) -> CaseAppearanceProfile:
    """Deterministically parse official finishes & fixed parts from SFFWiki text."""
    if case_id == "hyte-y70":
        return _y70_appearance(wiki_title)
    combined_colors = color_text.strip()
    seen: list[str] = []
    if combined_colors:
        for finish_id, pattern in _FINISH_RULES:
            if pattern.search(combined_colors) and finish_id not in seen:
                seen.append(finish_id)

    finishes = [CaseFinishSpec.model_validate(KNOWN_FINISH_PRESETS[fid]) for fid in seen]

    fixed_parts: list[CaseFixedPartSpec] = []
    full_text = f"{color_text}\n{description_text}"
    if _FIXED_SIDE_MESH_BLACK_RE.search(full_text):
        fixed_parts.append(
            CaseFixedPartSpec(
                role="side_mesh",
                label="측면 블랙 메쉬 패널 (전 색상 고정)",
                hex="#181b20",
                materialMatch=["T1 Perf Side", "SFF_Case_Fixed_Mesh"],
            )
        )
    if _FIXED_WOOD_FRONT_RE.search(full_text):
        fixed_parts.append(
            CaseFixedPartSpec(
                role="wood_front",
                label="전면 월넛 우드 패널 (고정)",
                hex="#6f4a2e",
                materialMatch=["SFF_Case_Fixed_Wood"],
            )
        )

    return CaseAppearanceProfile(
        caseId=case_id,
        wikiTitle=wiki_title,
        source="wiki-rules" if (finishes or fixed_parts) else "seed",
        finishes=finishes,
        fixedParts=fixed_parts,
    )


def _part_finish(
    fid: str, label: str, albedo: str, secondary: str, rail: str, metalness: float, roughness: float,
    two_tone: bool = False,
) -> CaseFinishSpec:
    return CaseFinishSpec(
        id=fid, label=label, swatchHex=albedo, albedoHex=albedo, secondaryHex=secondary, railHex=rail,
        metalness=metalness, roughness=roughness, isTwoTone=two_tone,
    )


# Parts are mostly molded plastic (fans, shrouds) and coated fins, so painted colors stay far less metallic
# than the anodized case presets above; bare silver and copper are heatsink metal.
# albedo = frame / fins, secondary = rotor / shroud, rail = trim.
_PART_FINISH_RULES: tuple[tuple[CaseFinishSpec, str], ...] = (
    (_part_finish("black", "Black", "#2a2b30", "#3a3b41", "#1c1d21", 0.12, 0.50), r"블랙|검정색?|검은색|흑색|black"),
    (_part_finish("white", "White", "#e6e8eb", "#dcdfe3", "#c9cdd3", 0.05, 0.46), r"화이트|흰색|하얀색|백색|white"),
    (_part_finish("silver", "Silver", "#c4c7c9", "#d2d4d6", "#9da2a8", 0.82, 0.32),
     r"(?:실버|은색|silver)(?!\s*(?:그레이|gr[ae]y))"),
    (_part_finish("grey", "Grey", "#55575d", "#6b6d74", "#3e4046", 0.15, 0.50),
     r"그레이|회색|건메탈|티타늄|gr[ae]y|gunmetal|titanium"),
    # In this market brown means the sand frame / brown rotor pairing.
    (_part_finish("brown", "Brown", "#dcc09c", "#754632", "#503025", 0.04, 0.50, True), r"브라운|갈색|brown"),
    (_part_finish("copper", "Copper", "#c87a50", "#b8683c", "#a65c36", 0.90, 0.26), r"코퍼|구리|동색|copper"),
    (_part_finish("beige", "Beige", "#d8c7ac", "#cbb898", "#b5a283", 0.04, 0.50), r"베이지|크림|beige|cream"),
    (_part_finish("gold", "Gold", "#c9a45c", "#b8924a", "#9c7a3b", 0.85, 0.30), r"골드|금색|gold"),
    (_part_finish("red", "Red", "#a8232b", "#8c1d24", "#6f171d", 0.12, 0.45), r"레드|빨간색|빨강|red"),
    (_part_finish("pink", "Pink", "#e8aebd", "#dc9bad", "#c98799", 0.05, 0.46), r"핑크|분홍색?|pink"),
    (_part_finish("blue", "Blue", "#2f5f9e", "#274f85", "#1f3f6a", 0.12, 0.45), r"블루|파란색|파랑|네이비|blue|navy"),
    (_part_finish("green", "Green", "#5a7a5f", "#4b6750", "#3c5340", 0.12, 0.48), r"그린|초록색?|녹색|green"),
    (_part_finish("purple", "Purple", "#7a68a8", "#67578f", "#544775", 0.12, 0.46), r"퍼플|보라색?|purple"),
)
_PART_COLOR_RE = re.compile(
    "|".join(f"(?P<{finish.id}>(?<![a-z])(?:{pattern})(?![a-z]))" for finish, pattern in _PART_FINISH_RULES),
    re.IGNORECASE,
)
_PART_FINISHES = {finish.id: finish for finish, _ in _PART_FINISH_RULES}
_PART_TWO_TONE_RE = re.compile(r"(?:투|듀얼|two|dual|2)[\s\-]*(?:톤|tone)", re.IGNORECASE)
_COMPONENT_RE = re.compile(
    r"프레임|블레이드|날개|로터|임펠러|하우징|쉬라우드|슈라우드|방열판|히트싱크|베이스|펌프|라디에이터"
    r"|(?<![a-z])(?:frame|blade|rotor|impeller|hub|housing|shroud|fin|heat\s?sink|base|pump|radiator)s?(?![a-z])",
    re.IGNORECASE,
)
# "White LED", "White RGB lighting" and "White (LED only)" name the color of the light.
_LIGHT_WORDS = r"(?:a?rgb|leds?|lighting|조명)(?![a-z])(?:\s*(?:a?rgb|leds?|lighting|조명|only|전용)(?![a-z]))*"
_LIGHT_COLOR_RE = re.compile(rf"[^\s,/()]+\s*(?:\(\s*{_LIGHT_WORDS}\s*\)|{_LIGHT_WORDS})", re.IGNORECASE)


def _part_color_ids(text: str) -> list[str]:
    return list(dict.fromkeys(m.lastgroup for m in _PART_COLOR_RE.finditer(text) if m.lastgroup))


def extract_part_finishes_from_color_text(color_text: str, part_name: str = "") -> list[CaseFinishSpec]:
    """Official part colorways named in a wiki color field; empty unless there is a real choice (two or more).

    The color in ``part_name`` goes first, because the model of e.g. "... White" is authored in white.
    """
    # Entries that are two-tone or name a color per component combine colors in one product; lighting is no finish.
    clauses = [clause for clause in re.split(r"[,;·\n](?![^()]*\))", color_text or "")
               if not _PART_TWO_TONE_RE.search(clause) and not _COMPONENT_RE.search(clause)]
    found = _part_color_ids(_LIGHT_COLOR_RE.sub(" ", ", ".join(clauses)))
    if len(found) < 2:
        return []
    native = next((fid for fid in _part_color_ids(part_name or "") if fid in found), None)
    if native:
        found.sort(key=lambda fid: fid != native)
    return [_PART_FINISHES[fid].model_copy() for fid in found]


def _build_llm_prompt(case_id: str, wiki_title: str, source_text: str) -> str:
    return (
        "You are an SFF PC hardware data extractor. Extract ONLY official retail colorways, "
        "fixed-color parts (parts that stay the same color across all finishes, such as black "
        "side mesh or walnut wood front), and default power/logo LED info from the SFFWiki text.\n"
        "Respond with valid JSON ONLY (no markdown fences) matching:\n"
        '{"finishes":[{"id":"obsidian|silver|titanium|e-white|two-tone|gunmetal|jade|midnight|<slug>",'
        '"label":"<Official English Label>","swatchHex":"#rrggbb","albedoHex":"#rrggbb",'
        '"secondaryHex":"#rrggbb","railHex":"#rrggbb","metalness":0.8,"roughness":0.3,"isTwoTone":false}],'
        '"fixedParts":[{"role":"side_mesh|wood_front|chassis","label":"<Korean label>","hex":"#rrggbb",'
        '"materialMatch":["SFF_Case_Fixed_Mesh"]}],'
        '"defaultLed":null}\n'
        f"Case ID: {case_id}\nWiki Title: {wiki_title}\nSource Text:\n{source_text[:3000]}"
    )


def _safe_float(val: Any, default: float, lo: float, hi: float) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(num):
        return default
    return max(lo, min(hi, num))


AppearanceInput = tuple[str, Optional[str], str, str]


def _bounded_list(value: Any, limit: int) -> list:
    return value[:limit] if isinstance(value, list) else []


def _material_matches(value: Any) -> list[str]:
    return [
        match.strip()[:64]
        for match in _bounded_list(value, 16)
        if isinstance(match, str) and match.strip()
    ]


def _parse_llm_json(raw: str, case_id: str, wiki_title: Optional[str]) -> Optional[CaseAppearanceProfile]:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL).strip()
    try:
        data = json.loads(cleaned)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None

    finishes: list[CaseFinishSpec] = []
    seen_fids: set[str] = set()
    for item in _bounded_list(data.get("finishes"), 12):
        if not isinstance(item, dict):
            continue
        try:
            fid = re.sub(r"[^a-z0-9\-]+", "-", str(item.get("id") or "").lower()).strip("-")[:32]
            if not fid or fid in seen_fids:
                continue
            seen_fids.add(fid)
            preset = KNOWN_FINISH_PRESETS.get(fid, KNOWN_FINISH_PRESETS["obsidian"])
            finishes.append(
                CaseFinishSpec(
                    id=fid,
                    label=str(item.get("label") or preset["label"])[:48],
                    swatchHex=_valid_hex(item.get("swatchHex"), preset["swatchHex"]),
                    albedoHex=_valid_hex(item.get("albedoHex"), preset["albedoHex"]),
                    secondaryHex=_valid_hex(item.get("secondaryHex"), preset["secondaryHex"]),
                    railHex=_valid_hex(item.get("railHex"), preset["railHex"]),
                    metalness=_safe_float(item.get("metalness"), float(preset["metalness"]), 0.0, 1.0),
                    roughness=_safe_float(item.get("roughness"), float(preset["roughness"]), 0.05, 1.0),
                    isTwoTone=bool(item.get("isTwoTone", preset.get("isTwoTone", False))),
                )
            )
        except Exception:
            continue

    fixed_parts: list[CaseFixedPartSpec] = []
    for fp in _bounded_list(data.get("fixedParts"), 8):
        if not isinstance(fp, dict):
            continue
        try:
            role = str(fp.get("role") or "").strip()[:40]
            if not role:
                continue
            fixed_parts.append(
                CaseFixedPartSpec(
                    role=role,
                    label=str(fp.get("label") or "").strip()[:64] or None,
                    hex=_valid_hex(fp.get("hex"), "#181b20"),
                    materialMatch=_material_matches(fp.get("materialMatch")),
                )
            )
        except Exception:
            continue

    led_obj: Optional[LedProfileSpec] = None
    raw_led = data.get("defaultLed")
    if isinstance(raw_led, dict) and raw_led.get("zone"):
        mode = raw_led.get("mode")
        if mode not in ("fixed", "argb", "off"):
            mode = "fixed"
        led_obj = LedProfileSpec(
            zone=str(raw_led["zone"])[:32],
            hex=_valid_hex(raw_led.get("hex"), "#ff5a2a"),
            mode=cast(Literal["fixed", "argb", "off"], mode),
        )

    if not finishes and not fixed_parts and led_obj is None:
        return None
    return CaseAppearanceProfile(
        caseId=case_id,
        wikiTitle=wiki_title,
        source="wiki-llm",
        finishes=finishes,
        fixedParts=fixed_parts,
        defaultLed=led_obj,
    )


class CaseAppearanceExtractor:
    """SQLite-cached hybrid extractor (rules + optional lightweight LLM)."""

    def __init__(
        self,
        db_path: Path,
        llm_enabled: bool = False,
        gemini_api_key: Optional[str] = None,
        gemini_model: str = "gemini-2.5-flash-lite",
        llm_callable: Optional[Callable[[str], str]] = None,
    ) -> None:
        self._db_path = db_path
        self._llm_enabled = llm_enabled
        self._gemini_api_key = gemini_api_key
        self._gemini_model = gemini_model
        self._llm_callable = llm_callable
        self._lock = threading.Lock()
        self._init_db()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """One transaction on a connection that is always closed."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, closing(sqlite3.connect(str(self._db_path), timeout=5.0)) as conn, conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            yield conn

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS case_appearance_cache (
                    case_id TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    profile_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (case_id, content_hash)
                )
                """
            )

    def _get_cached(self, case_id: str, content_hash: str) -> Optional[CaseAppearanceProfile]:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT profile_json FROM case_appearance_cache WHERE case_id = ? AND content_hash = ?",
                (case_id, content_hash),
            ).fetchone()
        if not row:
            return None
        try:
            profile = CaseAppearanceProfile.model_validate_json(row[0])
        except Exception:
            return None
        if profile.source == "wiki-llm":
            for part in profile.fixedParts:
                part.materialMatch = _material_matches(part.materialMatch)
        return profile

    def _put_cached(self, case_id: str, content_hash: str, profile: CaseAppearanceProfile) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO case_appearance_cache
                    (case_id, content_hash, profile_json, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (case_id, content_hash, profile.model_dump_json(), now),
            )

    def _call_llm(self, prompt: str) -> Optional[str]:
        if self._llm_callable is not None:
            return self._llm_callable(prompt)
        if not (self._llm_enabled and self._gemini_api_key):
            return None
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._gemini_model}:generateContent"
        )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
        }
        try:
            resp = httpx.post(
                url,
                json=payload,
                headers={"x-goog-api-key": self._gemini_api_key},
                timeout=12.0,
            )
            resp.raise_for_status()
            body = resp.json()
            return body["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as exc:
            log.warning("Lightweight LLM appearance extraction failed: %s", exc)
            return None

    def extract(
        self,
        case_id: str,
        wiki_title: Optional[str] = None,
        color_text: str = "",
        description_text: str = "",
        allow_llm: bool = True,
        on_llm_cache_miss: Optional[Callable[[AppearanceInput], None]] = None,
    ) -> CaseAppearanceProfile:
        """Extract appearance profile with SQLite caching by content hash."""
        if case_id == "hyte-y70":
            return _y70_appearance(wiki_title)
        source_text = f"colors: {color_text.strip()}\ndesc: {description_text.strip()}".strip()
        content_hash = hashlib.sha256(source_text.encode("utf-8")).hexdigest()[:24]

        cached = self._get_cached(case_id, content_hash)
        if cached is not None:
            return cached

        rule_profile = extract_appearance_rules(
            case_id=case_id,
            wiki_title=wiki_title,
            color_text=color_text,
            description_text=description_text,
        )

        # Invoke lightweight LLM only when configured and we have rich natural-language text
        has_llm = self._llm_callable is not None or (self._llm_enabled and bool(self._gemini_api_key))
        if has_llm and (color_text.strip() or description_text.strip()):
            if not allow_llm:
                if on_llm_cache_miss is not None:
                    on_llm_cache_miss((case_id, wiki_title, color_text, description_text))
                return rule_profile
            raw = self._call_llm(_build_llm_prompt(case_id, wiki_title or case_id, source_text))
            if raw:
                llm_profile = _parse_llm_json(raw, case_id, wiki_title)
                if llm_profile is not None:
                    self._put_cached(case_id, content_hash, llm_profile)
                    return llm_profile

        if rule_profile.source != "seed":
            self._put_cached(case_id, content_hash, rule_profile)
        return rule_profile
