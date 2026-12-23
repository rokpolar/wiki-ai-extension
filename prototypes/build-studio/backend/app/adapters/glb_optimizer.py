"""Optional Meshopt compression with metadata checks and a lossless fallback."""

import json
import logging
import shutil
import struct
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from ..domain.glb_validator import _document, validate_glb_bytes
from ..domain.models import GlbOptimization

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


def _compress(executable: str, data: bytes) -> bytes | None:
    with TemporaryDirectory(prefix="studio-optimize-") as directory:
        source, output = Path(directory) / "in.glb", Path(directory) / "out.glb"
        source.write_bytes(data)
        subprocess.run([executable, "-i", str(source), "-o", str(output), "-cc", "-kn", "-km", "-ke"],
                       check=True, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return output.read_bytes() if 20 <= output.stat().st_size <= len(data) else None


def _optimized(executable: str, data: bytes, category: str) -> bytes | None:
    """The compressed model if it is no larger than ``data`` and equivalent to it, else None."""
    original = validate_glb_bytes(data, category, max_bytes=len(data))
    candidate = _compress(executable, data)
    if candidate is None or len(candidate) != struct.unpack_from("<I", candidate, 8)[0]:
        return None
    source, document = _document(data, len(data)), _document(candidate, len(data))
    if not MESHOPT.intersection(document.get("extensionsUsed", [])):
        return None
    metadata = Counter(_metadata(source))
    candidate = _restore_file_extras(candidate, source, document)
    if len(candidate) > len(data):
        return None
    if Counter(_metadata(document)) != metadata:
        log.warning("gltfpack changed GLB metadata")
        return None
    validated = validate_glb_bytes(candidate, category, max_bytes=len(data))
    return None if original.eligibleForSubmission and not validated.eligibleForSubmission else candidate


def optimize_glb(data: bytes, category: str) -> tuple[bytes, GlbOptimization]:
    """Compress with gltfpack where it is installed; the original is kept whenever that is not safe."""
    final = None
    if executable := shutil.which("gltfpack"):
        try:
            final = _optimized(executable, data, category)
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, RecursionError,
                struct.error) as exc:
            log.warning("gltfpack could not optimize GLB (%s)", type(exc).__name__)
    method = "original" if final is None else "gltfpack"
    final = data if final is None else final
    return final, GlbOptimization(
        optimized=method != "original", method=method, originalBytes=len(data), finalBytes=len(final))
