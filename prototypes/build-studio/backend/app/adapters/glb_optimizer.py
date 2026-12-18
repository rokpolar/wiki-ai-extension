"""Optional Meshopt compression with metadata checks and a lossless fallback."""

import json
import logging
import shutil
import struct
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from ..config import STUDIO_ROOT
from ..domain.glb_validator import GlbParseError, _document, validate_glb_bytes
from ..domain.models import GlbOptimization

# scripts/ was reorganized into subfolders; keep the legacy location as a fallback.
_OPTIMIZE_SCRIPTS = (STUDIO_ROOT / "scripts" / "ops" / "optimize-glb.mjs", STUDIO_ROOT / "scripts" / "optimize-glb.mjs")

log = logging.getLogger(__name__)
MESHOPT = {"EXT_meshopt_compression", "KHR_meshopt_compression"}


def _metadata(value, scope=()):
    """Track extras by object type and name, independently of array reordering."""
    if isinstance(value, dict):
        name = value.get("name")
        if scope in (("nodes",), ("materials",)) and name is not None:
            yield (scope, name, "name")
        if "extras" in value:
            yield (scope, name, json.dumps(value["extras"], sort_keys=True))
        for key, child in value.items():
            if key != "extras":
                yield from _metadata(child, (*scope, key))
    elif isinstance(value, list):
        for child in value:
            yield from _metadata(child, scope)


def _restore_file_extras(data, source, output):
    """Restore extras gltfpack drops from unambiguous file-level objects."""
    pairs = [(source, output), (source["asset"], output["asset"])]
    if len(source.get("scenes", [])) == len(output.get("scenes", [])) == 1:
        pairs.append((source["scenes"][0], output["scenes"][0]))
    restored = False
    for before, after in pairs:
        if "extras" in before and "extras" not in after:
            after["extras"] = before["extras"]
            restored = True
    if not restored:
        return data

    json_size = struct.unpack_from("<I", data, 12)[0]
    binary_chunk = data[20 + json_size:]
    payload = json.dumps(output, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    return struct.pack("<4sIII4s", b"glTF", 2, 20 + len(payload) + len(binary_chunk),
                       len(payload), b"JSON") + payload + binary_chunk


def _commands(source, output):
    if executable := shutil.which("gltfpack"):
        yield "gltfpack", [executable, "-i", str(source), "-o", str(output), "-cc", "-kn", "-km", "-ke"]
    script = next((p for p in _OPTIMIZE_SCRIPTS if p.is_file()), _OPTIMIZE_SCRIPTS[0])
    if script.is_file() and (executable := shutil.which("node")):
        yield "node-meshopt", [executable, str(script), str(source), str(output)]


def optimize_glb(data: bytes, category: str) -> tuple[bytes, GlbOptimization]:
    def result(final, method):
        return final, GlbOptimization(
            optimized=method != "original", method=method,
            originalBytes=len(data), finalBytes=len(final),
        )

    try:
        original = validate_glb_bytes(data, category, max_bytes=len(data))
        source_doc = _document(data, len(data))
        original_metadata = Counter(_metadata(source_doc))
        with TemporaryDirectory(prefix="studio-optimize-") as directory:
            source = Path(directory) / "in.glb"
            output = source.with_name("out.glb")
            source.write_bytes(data)
            for method, command in _commands(source, output):
                try:
                    output.unlink(missing_ok=True)
                    subprocess.run(command, check=True, timeout=15,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if not 20 <= output.stat().st_size <= len(data):
                        continue
                    candidate = output.read_bytes()
                    if len(candidate) != struct.unpack_from("<I", candidate, 8)[0]:
                        continue
                    document = _document(candidate, len(data))
                    if not MESHOPT.intersection(document.get("extensionsUsed", [])):
                        continue
                    if method == "gltfpack":
                        candidate = _restore_file_extras(candidate, source_doc, document)
                    if len(candidate) > len(data):
                        continue
                    if Counter(_metadata(document)) != original_metadata:
                        log.warning("%s changed GLB metadata", method)
                        continue
                    validated = validate_glb_bytes(candidate, category, max_bytes=len(data))
                    if original.eligibleForSubmission and not validated.eligibleForSubmission:
                        continue
                    return result(candidate, method)
                except (OSError, subprocess.SubprocessError, ValueError, TypeError,
                        KeyError, RecursionError, struct.error) as exc:
                    log.warning("%s could not optimize GLB (%s)", method, type(exc).__name__)
    except (OSError, GlbParseError, TypeError, RecursionError) as exc:
        log.warning("GLB optimization skipped (%s)", type(exc).__name__)
    return result(data, "original")
