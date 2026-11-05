"""Pure shared execution contract, also loaded by adapters without the API app."""

CONTRACT_VERSION = "2026-10-25.1"
DRAFT_BACKEND = "mediawiki"
EXECUTORS = ("web", "work", "codex")


def execution(mode, run_key, *, draft_backend=DRAFT_BACKEND):
    if mode not in {"draft", "publish"} or not run_key:
        raise ValueError("explicit_mode_and_run_key_required")
    if draft_backend not in {"legacy", DRAFT_BACKEND}:
        raise ValueError("invalid_draft_backend")
    return {
        "mode": mode,
        "run_key": run_key,
        "draft_backend": draft_backend,
        "automation_contract": CONTRACT_VERSION,
    }


def from_manifest(data, mode, new_run_key):
    """A handoff carries the old intent; a different CLI mode is an error."""
    if data.get("mode") and data["mode"] != mode:
        raise ValueError("immutable_manifest_mode")
    return execution(
        mode,
        data.get("run_key") or new_run_key,
        draft_backend=data.get("draft_backend", DRAFT_BACKEND),
    )
