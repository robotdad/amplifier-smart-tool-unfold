"""Retained text correction: deterministic source tests, not rendered-media proof."""

import builtins
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_forks import inventory, no_execution, records, seed

from unfold import Unfold, UnfoldError
from unfold.backend import text_element
from unfold.forks import _Files
from unfold.models import Scene
from unfold.store import uid, write_json

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Patch requires POSIX descriptors")


def seeded(tmp_path, *, kind="text", resources=False, custom_font=False):
    tool, revision, source, video = seed(tmp_path, resources=resources)
    raw = {
        "title": "Retained correction", "duration": 2,
        "explanation": "A deterministic correction fixture, not accepted media.",
        "elements": [
            {"id": "title", "kind": kind, "x": 37, "y": 43, "width": 600,
             "height": 180, "text": "Original title", "label": "Keep label", "opacity": 1},
            {"id": "other", "kind": "card", "x": 700, "y": 300, "width": 300,
             "height": 200, "text": "Untouched card", "opacity": 0.7},
        ],
        "tweens": [{"target": "title", "at": 0.25, "duration": 0.5, "x": 17},
                   {"target": "other", "at": 1, "duration": 0.75, "opacity": 1}],
    }
    fonts = {}
    if resources:
        fonts = json.loads((source / "fonts.json").read_text())
        fonts["2" * 32]["font"].update(weight=400, style="normal")
        write_json(source / "fonts.json", fonts)
    if custom_font:
        raw["elements"][0]["font_asset_id"] = "2" * 32
    scene = Scene.model_validate(raw)
    write_json(source / "scene.json", raw)  # Preserve absence of historical defaults.
    html = "<!-- exact retained prefix -->\n" + "\n".join(
        text_element(e, fonts) for e in scene.elements
    ) + '\n<script>/* keep timing and runtime bytes exactly */</script>\n'
    (source / "index.html").write_text(html)
    revision["source_sha256"] = tool.backend.source_hash(source)
    revision["shared_dependencies"] = {"reference_id": "b" * 32, "note": "unchanged"}
    tool.store.put("revision", revision)
    return tool, revision, source, video


def arguments(revision, **overrides):
    args = dict(revision_id=revision["id"], element_id="title",
                expected_source_sha256=revision["source_sha256"],
                expected={"text": "Original title"}, changes={"text": "Corrected title"},
                request_id=uid())
    args.update(overrides)
    return args


def assert_unpublished(tool, revision):
    assert tool.store.get(revision["project_id"])["current_revision"] == revision["id"]
    assert len(tool.store.list("revision")) == 1
    assert len(tool.store.list("artifact")) == 1


def forbid_intelligence(monkeypatch):
    real = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name == "unfold.agent" or name.startswith(("amplifier_agent", "amplifier_core")):
            pytest.fail("Deterministic patch initialized intelligence")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded)


@pytest.mark.parametrize("kind", ["text", "card"])
@pytest.mark.parametrize("custom_font", [False, True])
def test_exact_allowed_diff_dependencies_and_no_execution(tmp_path, monkeypatch, kind, custom_font):
    tool, revision, source, _ = seeded(tmp_path, kind=kind, resources=True, custom_font=custom_font)
    before = inventory(source)
    old_record = copy.deepcopy(revision)
    before_records = records(tool)
    raw = json.loads(before["scene.json"])
    fonts = json.loads(before["fonts.json"])
    old_element = Scene.model_validate(raw).elements[0]
    no_execution(tool, monkeypatch)
    forbid_intelligence(monkeypatch)
    monkeypatch.setattr(tool.backend, "source_hash", lambda *a, **kw: pytest.fail("Path hash reopen"))
    args = arguments(revision, expected={"text": "Original title", "line_height": 1.22},
                     changes={"text": '<Corrected & safe>\nSecond line', "line_height": 1.4})
    result = tool.patch_text(**args)
    patched = tool.store.get(result["revision_id"])
    copied = tool.store.root / patched["source"]
    after = inventory(copied)
    assert before.keys() == after.keys()
    assert {k for k in before if before[k] != after[k]} == {"scene.json", "index.html"}
    changed = copy.deepcopy(raw)
    changed["elements"][0].update(args["changes"])
    assert json.loads(after["scene.json"]) == changed
    replacement = Scene.model_validate(changed).elements[0]
    assert after["index.html"] == before["index.html"].replace(
        text_element(old_element, fonts).encode(), text_element(replacement, fonts).encode(), 1)
    assert b"&lt;Corrected &amp; safe&gt;<br>Second line" in after["index.html"]
    assert inventory(source) == before and tool.store.get(revision["id"]) == old_record
    for name in before:
        assert (source / name).stat().st_ino != (copied / name).stat().st_ino
        assert result["source_files"][name] == {
            "sha256": hashlib.sha256(after[name]).hexdigest(), "bytes": len(after[name])}
    assert result["base_revision"] == revision["id"]
    assert result["base_source_sha256"] == revision["source_sha256"]
    assert result["source_sha256"] != revision["source_sha256"]
    assert result["diff"] == {k: {"before": args["expected"][k], "after": v}
                              for k, v in args["changes"].items()}
    assert patched["artifacts"] == result["artifacts"] == []
    assert patched["feedback"] == "" and patched["feedback_target"] is None
    for key in ("render", "model_review", "evidence", "usage", "grant", "operation_id", "inherited_evidence"):
        assert key not in patched
    for key in ("brief", "selected_identity", "identity_version", "identity_provenance", "shared_dependencies"):
        assert patched[key] == revision[key]
    assert tool.store.get(revision["project_id"])["revisions"] == [revision["id"], patched["id"]]
    after_records = records(tool)
    assert all(after_records[k] == v for k, v in before_records.items() if k != revision["project_id"])
    assert not tool.store.list("operation")


@pytest.mark.parametrize("override", [
    {"revision_id": "../escape"}, {"request_id": "not-an-id"}, {"element_id": "../title"},
    {"expected_source_sha256": "short"}, {"changes": {}},
    {"expected": {"text": "Original title"}, "changes": {"x": 12}},
    {"expected": {}, "changes": {"text": "New"}},
    {"expected": {"text": "Original title", "line_height": 1.22}},
    {"changes": {"text": True}}, {"expected": {"text": 1}},
    {"expected": {"line_height": True}, "changes": {"line_height": 1.4}},
    {"expected": {"line_height": "1.22"}, "changes": {"line_height": 1.4}},
    {"expected": {"line_height": 1.22}, "changes": {"line_height": float("nan")}},
    {"expected": {"line_height": 1.22}, "changes": {"line_height": float("inf")}},
    {"expected": {"line_height": 1.22}, "changes": {"line_height": False}},
    {"changes": {"text": "Original title"}}, {"changes": {"text": "x" * 251}},
    {"expected": {"line_height": 1.22}, "changes": {"line_height": 0.49}},
    {"expected": {"line_height": 1.22}, "changes": {"line_height": 4.01}},
    {"expected": {"text": "Original title", "line_height": 1.22},
     "changes": {"text": "New", "line_height": 1.22}},
])
def test_invalid_and_noop_requests_never_publish(tmp_path, override):
    tool, revision, source, _ = seeded(tmp_path)
    before = inventory(source)
    with pytest.raises(UnfoldError) as caught:
        tool.patch_text(**arguments(revision, **override))
    assert caught.value.code == "INVALID_INPUT"
    assert_unpublished(tool, revision)
    assert inventory(source) == before


@pytest.mark.parametrize("override,code", [
    ({"expected_source_sha256": "0" * 64}, "MATERIAL_CHANGED"),
    ({"expected": {"text": "Wrong before"}}, "VALUE_MISMATCH"),
    ({"element_id": "missing"}, "INVALID_INPUT"),
    ({"expected": {"line_height": 1.3}, "changes": {"line_height": 1.4}}, "VALUE_MISMATCH"),
])
def test_exact_hash_before_values_and_element_required(tmp_path, override, code):
    tool, revision, _, _ = seeded(tmp_path)
    with pytest.raises(UnfoldError) as caught:
        tool.patch_text(**arguments(revision, **override))
    assert caught.value.code == code
    assert_unpublished(tool, revision)


def test_line_height_only_uses_effective_historical_default(tmp_path):
    tool, revision, _, _ = seeded(tmp_path)
    result = tool.patch_text(**arguments(revision, expected={"line_height": 1.22}, changes={"line_height": 1.5}))
    source = tool.store.root / tool.store.get(result["revision_id"])["source"]
    element = json.loads((source / "scene.json").read_text())["elements"][0]
    assert element["text"] == "Original title" and element["line_height"] == 1.5


@pytest.mark.parametrize("wrapper", ["comment", "script", "template", "duplicate-id",
                                   "template/", "textarea/", "select", "table", "svg"])
def test_only_real_unique_supported_target_markup_is_patchable(tmp_path, wrapper):
    tool, revision, source, _ = seeded(tmp_path)
    raw = json.loads((source / "scene.json").read_text())
    fragment = text_element(Scene.model_validate(raw).elements[0], {})
    if wrapper == "comment":
        html = "<!--" + fragment + '--><div id="title">Different visible content</div>'
    elif wrapper == "duplicate-id":
        html = fragment + '<div id="title">Another target</div>'
    else:
        html = f"<{wrapper}>" + fragment + f"</{wrapper.rstrip('/')}>"
    (source / "index.html").write_text(html)
    revision["source_sha256"] = tool.backend.source_hash(source)
    tool.store.put("revision", revision)
    with pytest.raises(UnfoldError) as caught:
        tool.patch_text(**arguments(revision))
    assert caught.value.code == "UNSUPPORTED"
    assert_unpublished(tool, revision)


def test_fork_still_rejects_null_source_digest(tmp_path):
    tool, revision, source, _ = seeded(tmp_path)
    revision["source_sha256"] = None
    artifact = tool.store.get(revision["artifacts"][0])
    artifact["source_sha256"] = None
    tool.store.put("revision", revision)
    tool.store.put("artifact", artifact)
    (source / "index.html").write_text("Tampered retained bytes")
    with pytest.raises(UnfoldError) as caught:
        tool.fork_revision(revision["id"], "Invalid source", request_id=uid())
    assert caught.value.code == "MATERIAL_CHANGED"
    assert len(tool.projects()) == 1


def test_svg_primitives_survive_and_unrendered_revision_can_continue(tmp_path):
    tool, revision, source, _ = seeded(tmp_path)
    html = (source / "index.html").read_text()
    svg = '<div id="decoration"><svg><path d="M 0 0 L 1 1"/><circle r="1"/></svg></div>'
    (source / "index.html").write_text(svg + html)
    revision["source_sha256"] = tool.backend.source_hash(source)
    tool.store.put("revision", revision)
    result = tool.patch_text(**arguments(revision))
    continued = tool.store.get(result["revision_id"])
    second = tool.patch_text(**arguments(
        continued, expected={"text": "Corrected title"}, changes={"text": "Next correction"}))
    assert tool.store.get(second["revision_id"])["artifacts"] == []
    new_source = tool.store.root / tool.store.get(second["revision_id"])["source"]
    assert (new_source / "index.html").read_text().startswith(svg)


@pytest.mark.parametrize("failure", ["unsuitable", "markup", "duplicate", "tamper", "missing-font"])
def test_unsupported_or_damaged_source_cannot_publish(tmp_path, failure):
    tool, revision, source, _ = seeded(tmp_path, resources=True, kind="line" if failure == "unsuitable" else "text")
    if failure == "markup":
        (source / "index.html").write_text("<div>Unsupported custom markup</div>")
    elif failure == "duplicate":
        html = (source / "index.html").read_text()
        (source / "index.html").write_text(html + html)
    elif failure == "tamper":
        (source / "gsap.min.js").write_text("changed retained runtime")
    elif failure == "missing-font":
        (source / "fonts" / ("2" * 32 + ".ttf")).unlink()
    if failure in {"markup", "duplicate"}:
        revision["source_sha256"] = tool.backend.source_hash(source)
        tool.store.put("revision", revision)
    with pytest.raises(UnfoldError) as caught:
        tool.patch_text(**arguments(revision))
    if failure in {"markup", "duplicate"}:
        assert caught.value.code == "UNSUPPORTED"
    assert_unpublished(tool, revision)


def test_retry_conflict_reopen_missing_original_and_stale_admission(tmp_path):
    tool, revision, source, video = seeded(tmp_path)
    args = arguments(revision)
    result = tool.patch_text(**args)
    reopened = Unfold(tool.store.root, tmp_path / "absent-backend")
    shutil.rmtree(source)
    video.unlink()
    assert reopened.patch_text(**args) == result
    assert reopened.mutation_status(args["request_id"])["result"] == result
    assert reopened.inspect(result["revision_id"])["source_integrity"] == "intact"
    with pytest.raises(UnfoldError) as caught:
        reopened.patch_text(**{**args, "changes": {"text": "Different"}})
    assert caught.value.code == "REQUEST_CONFLICT"
    with pytest.raises(UnfoldError) as caught:
        reopened.patch_text(**{**args, "request_id": uid()})
    assert caught.value.code == "STALE_BASE"
    assert len(reopened.store.list("revision")) == 2


@pytest.mark.parametrize("stage", ["copy", "revision", "completion"])
def test_interruption_retains_intent_and_never_replays(tmp_path, monkeypatch, stage):
    tool, revision, _, _ = seeded(tmp_path)
    args = arguments(revision)
    real = tool.store.put

    def fail(kind, data, db=None):
        if ((stage == "revision" and kind == "revision" and data["id"] != revision["id"])
                or (stage == "completion" and kind == "mutation_receipt" and data.get("status") == "completed")):
            raise OSError("Injected publication interruption")
        return real(kind, data, db)

    monkeypatch.setattr(tool.store, "put", fail)
    if stage == "copy":
        monkeypatch.setattr("unfold.forks.write_all", lambda *a, **kw: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(UnfoldError) as caught:
        tool.patch_text(**args)
    assert caught.value.code == "PATCH_INCOMPLETE"
    receipt = tool.mutation_status(args["request_id"])
    assert receipt["status"] == "incomplete" and receipt["planned"]["revision_id"]
    assert (tool.store.root / receipt["staging_path"]).is_dir()
    assert_unpublished(tool, revision)
    reopened = Unfold(tool.store.root)
    monkeypatch.setattr(reopened, "_copy_text_patch", lambda *a: pytest.fail("Replayed uncertain patch"))
    with pytest.raises(UnfoldError) as caught:
        reopened.patch_text(**args)
    assert caught.value.code == "MUTATION_INCOMPLETE"


def test_pending_owner_loss_survives_restart(tmp_path, monkeypatch):
    tool, revision, _, _ = seeded(tmp_path)
    args = arguments(revision)

    class OwnerLost(BaseException):
        pass

    real = tool.store.put

    def fail(kind, data, db=None):
        if kind == "mutation_receipt" and data.get("status") == "incomplete":
            raise OwnerLost()
        return real(kind, data, db)

    monkeypatch.setattr(tool.store, "put", fail)
    monkeypatch.setattr(tool, "_copy_text_patch", lambda *a: (_ for _ in ()).throw(OwnerLost()))
    with pytest.raises(OwnerLost):
        tool.patch_text(**args)
    reopened = Unfold(tool.store.root)
    assert reopened.mutation_status(args["request_id"])["status"] == "pending"
    with pytest.raises(UnfoldError) as caught:
        reopened.patch_text(**args)
    assert caught.value.code == "MUTATION_INCOMPLETE"
    assert_unpublished(tool, revision)


def test_lost_ack_returns_atomically_landed_result(tmp_path, monkeypatch):
    tool, revision, _, _ = seeded(tmp_path)
    real = tool._copy_text_patch
    calls = []

    def lost(*args):
        calls.append(True)
        real(*args)
        raise OSError("Lost acknowledgement after commit")

    monkeypatch.setattr(tool, "_copy_text_patch", lost)
    args = arguments(revision)
    result = tool.patch_text(**args)
    assert tool.patch_text(**args) == result
    assert calls == [True] and len(tool.store.list("revision")) == 2


def test_publication_rechecks_head(tmp_path, monkeypatch):
    tool, revision, _, _ = seeded(tmp_path)
    other = uid()
    real_inventory = _Files.inventory
    changed = False

    def raced(files, relative):
        nonlocal changed
        result = real_inventory(files, relative)
        if relative.endswith("/source") and relative.startswith("operations/") and not changed:
            changed = True
            project = tool.store.get(revision["project_id"])
            project.update(current_revision=other, revisions=[revision["id"], other])
            tool.store.put("project", project)
        return result

    monkeypatch.setattr(_Files, "inventory", raced)
    args = arguments(revision)
    with pytest.raises(UnfoldError) as caught:
        tool.patch_text(**args)
    assert caught.value.code == "STALE_BASE" and changed
    assert len(tool.store.list("revision")) == 1
    assert tool.store.get(revision["project_id"])["current_revision"] == other
    assert tool.mutation_status(args["request_id"])["status"] == "incomplete"


@pytest.mark.parametrize("which", ["origin-file", "origin-record", "copied-file"])
def test_publication_rechecks_retained_snapshot(tmp_path, monkeypatch, which):
    tool, revision, source, _ = seeded(tmp_path)
    real = _Files.write_new
    changed = False

    def raced(files, relative, content):
        nonlocal changed
        result = real(files, relative, content)
        if relative.endswith("/index.html") and not changed:
            changed = True
            if which == "origin-file":
                (source / "gsap.min.js").write_text("changed after staging")
            elif which == "origin-record":
                altered = copy.deepcopy(revision)
                altered["brief"]["intent"] = "Concurrent revision record edit"
                tool.store.put("revision", altered)
            else:
                (tool.store.root / relative).write_text("changed staged text")
        return result

    monkeypatch.setattr(_Files, "write_new", raced)
    args = arguments(revision)
    with pytest.raises(UnfoldError):
        tool.patch_text(**args)
    assert changed
    assert_unpublished(tool, revision)
    assert tool.mutation_status(args["request_id"])["status"] == "incomplete"


@pytest.mark.parametrize("same_request", [True, False])
def test_concurrent_requests_cannot_duplicate_or_overwrite_head(tmp_path, monkeypatch, same_request):
    tool, revision, _, _ = seeded(tmp_path)
    second = Unfold(tool.store.root)
    entered, release = threading.Event(), threading.Event()
    real = tool._copy_text_patch

    def paused(*args):
        entered.set()
        assert release.wait(10)
        return real(*args)

    monkeypatch.setattr(tool, "_copy_text_patch", paused)
    args = arguments(revision)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(tool.patch_text, **args)
        assert entered.wait(10)
        try:
            if same_request:
                with pytest.raises(UnfoldError) as caught:
                    second.patch_text(**args)
                assert caught.value.code == "MUTATION_INCOMPLETE"
            else:
                winner = second.patch_text(**{**args, "request_id": uid(), "changes": {"text": "Concurrent winner"}})
        finally:
            release.set()
        if same_request:
            winner = first.result(timeout=10)
            assert second.patch_text(**args) == winner
        else:
            with pytest.raises(UnfoldError) as caught:
                first.result(timeout=10)
            assert caught.value.code == "STALE_BASE"
    assert len(tool.store.list("revision")) == 2
    assert tool.store.get(revision["project_id"])["current_revision"] == winner["revision_id"]


def test_cli_library_parity_help_without_credentials_or_library_creation(tmp_path, monkeypatch, capsys):
    from unfold.cli import main
    from unfold.help import manifest, schemas

    for key in list(os.environ):
        if any(word in key for word in ("API_KEY", "TOKEN", "CREDENTIAL")):
            monkeypatch.delenv(key)
    forbid_intelligence(monkeypatch)
    absent = tmp_path / "help-must-not-create"
    monkeypatch.setattr(sys, "argv", ["unfold", "--library", str(absent), "call", "patch-text", "--help"])
    with pytest.raises(SystemExit) as caught:
        main()
    assert caught.value.code == 0
    help_text = capsys.readouterr().out
    assert "expected_source_sha256" in help_text and "request_id" in help_text
    assert "never replay" in help_text and "mutation-status" in help_text
    assert not absent.exists()
    assert manifest()["capabilities"]["patch-text"] == "deterministic"
    assert "*, request_id" in schemas()["capabilities"]["patch-text"]
    tool, revision, _, _ = seeded(tmp_path)
    no_execution(tool, monkeypatch)
    # CLI reopens a separate library; block class entry points too.
    monkeypatch.setattr(Unfold, "_produce", lambda *a, **kw: pytest.fail("CLI invoked model production"))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("CLI launched subprocess"))
    args = arguments(revision)
    from io import StringIO

    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(args)))
    monkeypatch.setattr(sys, "argv", ["unfold", "--library", str(tool.store.root), "call", "patch-text", "--args", "-"])
    main()
    payload = json.loads(capsys.readouterr().out)
    assert payload == tool.patch_text(**args)
    assert tool.mutation_status(args["request_id"])["result"] == payload
