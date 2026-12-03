"""Deterministic retained text corrections, with fork-style durable publication."""

import copy
import hashlib
import json
import math
import os
import re
import time
from html.parser import HTMLParser

from pydantic import ValidationError

from .backend import text_element
from .forks import ID, MAX_METADATA, SHA, _Files, _relative, _validate_source
from .models import ELEMENT_ID_PATTERN, Scene, UnfoldError
from .store import uid


def _input(message):
    raise UnfoldError("INVALID_INPUT", message)


class _TargetMarkup(HTMLParser):
    """Locate real target start tags, excluding comments and inert/raw text."""
    def __init__(self, document, identity):
        super().__init__(convert_charrefs=False)
        self.identity = identity
        self.targets = []
        self.stack = []
        self.unsupported = False
        self.lines = [0]
        self.lines.extend(m.end() for m in re.finditer("\n", document))
        self.feed(document)

    def handle_startendtag(self, tag, attrs):
        # HTML does not self-close non-void elements. HTMLParser does; fail closed
        # rather than disagree with the browser about template/raw-text ancestry.
        foreign = "svg" in self.stack
        if not foreign and tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input",
                                       "link", "meta", "param", "source", "track", "wbr"}:
            self.unsupported = True
        self.handle_starttag(tag, attrs)
        if foreign:
            self.handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        if any(k == "id" and v == self.identity for k, v in attrs):
            line, column = self.getpos()
            self.targets.append((self.lines[line - 1] + column,
                                 # Generated targets have only html/body/div ancestry.
                                 # Reject other insertion modes (select/table/raw text,
                                 # foreign content, etc.) rather than emulate a browser.
                                 all(t in {"html", "body", "div"} for t in self.stack)))
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
                       "meta", "param", "source", "track", "wbr"}:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            self.stack = self.stack[:len(self.stack) - 1 - self.stack[::-1].index(tag)]


def _patch_source(files, source, inventory, payload):
    """Change data and exactly one code-owned HTML fragment, never re-author media."""
    raw = files.read_json(source + "/scene.json", inventory["scene.json"])
    scene = Scene.model_validate(raw, context={"retained_source": True})
    element = next((e for e in scene.elements if e.id == payload["element_id"]), None)
    if element is None or element.kind not in {"text", "card"}:
        _input("Select an existing text or card element.")
    for key, value in payload["expected"].items():
        if getattr(element, key) != value:
            raise UnfoldError("VALUE_MISMATCH", "Expected before value does not match retained " + key + ".")
    changes = payload["changes"]
    if any(getattr(element, k) == v for k, v in changes.items()):
        _input("Every supplied change must differ from its before value.")
    changed = copy.deepcopy(raw)
    target = next(e for e in changed["elements"] if e["id"] == element.id)
    target.update(changes)
    validated = Scene.model_validate(changed, context={"retained_source": True})
    replacement = next(e for e in validated.elements if e.id == element.id)
    fonts = (files.read_json(source + "/fonts.json", inventory["fonts.json"])
             if "fonts.json" in inventory else {})
    if element.font_asset_id:
        from .fonts import inspect_font

        # Inspect held verified bytes, not a reopened path or shared identity asset.
        face = fonts[element.font_asset_id]
        local = "fonts/" + element.font_asset_id + face["suffix"]
        inspect_font(files.read_bytes(source + "/" + local, inventory[local]),
                     suffix=face["suffix"], text=replacement.text + replacement.label)
    html = files.read_bytes(source + "/index.html", inventory["index.html"]).decode("utf-8")
    before = text_element(element, fonts)
    after = text_element(replacement, fonts)
    markup = _TargetMarkup(html, element.id)
    targets = markup.targets
    if (markup.unsupported or len(targets) != 1 or not targets[0][1] or not html.startswith(before, targets[0][0])
            or html.count(before) != 1):
        raise UnfoldError("UNSUPPORTED", "Selected retained text markup is not the supported generated form.")
    diff = {key: {"before": getattr(element, key), "after": value} for key, value in changes.items()}
    return {"scene.json": (json.dumps(changed, indent=2) + "\n").encode(),
            "index.html": html.replace(before, after, 1).encode()}, diff


class TextPatches:
    def patch_text(self, revision_id, element_id, expected_source_sha256, expected, changes, *, request_id):
        """Correct text (and optional line_height) on the current retained revision.

        No model, grant, render or review. Required exact before values and digest;
        stable request_id recovers completed work, never replays incomplete staging.
        """
        if (not isinstance(revision_id, str) or not ID.fullmatch(revision_id)
                or not isinstance(request_id, str) or not ID.fullmatch(request_id)
                or not isinstance(element_id, str) or not re.fullmatch(ELEMENT_ID_PATTERN, element_id)
                or not isinstance(expected_source_sha256, str) or not SHA.fullmatch(expected_source_sha256)):
            _input("Use valid revision/request IDs, element ID and source SHA-256.")
        if (not isinstance(changes, dict) or not changes or changes.keys() - {"text", "line_height"}
                or not isinstance(expected, dict) or expected.keys() != changes.keys()):
            _input("Changes allow text and optional line_height only; expected must contain exactly the same fields.")
        for values in (expected, changes):
            if "text" in values and not isinstance(values["text"], str):
                _input("Text must be a string.")
            if "line_height" in values and (type(values["line_height"]) not in {int, float}
                    or not math.isfinite(values["line_height"])):
                _input("Line height must be a finite number.")
        payload = copy.deepcopy({"revision_id": revision_id, "element_id": element_id,
                                 "expected_source_sha256": expected_source_sha256,
                                 "expected": expected, "changes": changes})
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT 1 FROM records WHERE id=?", (request_id,)).fetchone()
            if row:
                old = self.store.get(request_id, db=db)
                if (old.get("kind") != "mutation_receipt" or old.get("operation") != "patch_text"
                        or old.get("fingerprint") != fingerprint):
                    raise UnfoldError("REQUEST_CONFLICT", "Request identity is bound to different work.")
                if old["status"] == "completed":
                    return old["result"]
                raise UnfoldError("MUTATION_INCOMPLETE", "Patch is pending or incomplete; no work was replayed.",
                                  "Read mutation_status(request_id) for planned revision and staging.")
            if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
                raise UnfoldError("UNSUPPORTED", "Text patch requires POSIX no-follow directory descriptors.")
            origin = self.store.get(revision_id, "revision", db)
            project = self.store.get(origin["project_id"], "project", db)
            self._patch_head(origin, project)
            if origin.get("source_sha256") != expected_source_sha256:
                raise UnfoldError("MATERIAL_CHANGED", "Expected source digest does not match revision.")
            source = _relative(origin["source"])
            if source.name != "source" or len(source.parts) != 3:
                raise UnfoldError("UNSUPPORTED", "Unsupported retained source location.")
            if len(json.dumps([origin, project]).encode()) > MAX_METADATA:
                raise UnfoldError("RESOURCE_LIMIT", "Retained patch metadata exceeds fork metadata allowance.")
            receipt = {"id": request_id, "kind": "mutation_receipt", "operation": "patch_text",
                       "payload": payload, "fingerprint": fingerprint, "status": "pending",
                       "accepted_at": time.time(), "planned": {"revision_id": uid()},
                       "staging_path": "operations/" + uid()}
            self.store.put("mutation_receipt", receipt, db)
            self.store.event("mutation_accepted", request_id, {"operation": "patch_text"}, db)
        try:
            return self._copy_text_patch(receipt, origin, project)
        except BaseException as exc:
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                current = self.store.get(request_id, "mutation_receipt", db)
                if current["status"] == "completed":
                    return current["result"]
                error = exc if isinstance(exc, UnfoldError) else UnfoldError(
                    "INVALID_INPUT" if isinstance(exc, (ValidationError, ValueError, KeyError)) else "PATCH_INCOMPLETE",
                    "Retained text patch could not be published.",
                    "Inspect mutation_status; partial staging is not a revision and is never automatically replayed.")
                current.update(status="incomplete", incomplete_at=time.time(), error=error.as_dict())
                self.store.put("mutation_receipt", current, db)
                self.store.event("mutation_incomplete", request_id, {"operation": "patch_text"}, db)
            raise error from exc

    @staticmethod
    def _patch_head(origin, project):
        if project.get("current_revision") != origin["id"] or origin["id"] not in project.get("revisions", []):
            raise UnfoldError("STALE_BASE", "Text correction requires the project's current retained revision.")

    def _copy_text_patch(self, receipt, origin, project):
        source, staging = origin["source"], receipt["staging_path"]
        target = staging + "/source"
        with _Files(self.store) as files:
            inventory = files.inventory(source)
            _validate_source(files, source, origin["source_sha256"], inventory)
            changed, diff = _patch_source(files, source, inventory, receipt["payload"])
            files.directory("operations")
            files.directory(staging, create=True)
            files.directory(target, create=True)
            for local, checked in inventory.items():
                if local not in changed:
                    files.file(source + "/" + local, checked, target + "/" + local)
            for local, content in changed.items():
                files.write_new(target + "/" + local, content)
            copied = files.inventory(target)
            for local, checked in copied.items():
                expected = (hashlib.sha256(changed[local]).hexdigest(), len(changed[local])) if local in changed else (
                    inventory[local]["sha256"], inventory[local]["size"])
                if (checked["sha256"], checked["size"]) != expected:
                    raise UnfoldError("MATERIAL_CHANGED", "Staged source differs from the exact allowed patch.")
            if copied.keys() != inventory.keys():
                raise UnfoldError("MATERIAL_CHANGED", "Staged source file set changed.")
            checksum = _validate_source(files, target, None, copied, compute_only=True)
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                current_project = self.store.get(project["id"], "project", db)
                self._patch_head(origin, current_project)
                if self.store.get(origin["id"], "revision", db) != origin:
                    raise UnfoldError("MATERIAL_CHANGED", "Origin record changed during patch.")
                if self.store.get(receipt["id"], "mutation_receipt", db) != receipt:
                    raise UnfoldError("MUTATION_INCOMPLETE", "Patch intent changed before publication.")
                if files.inventory(source) != inventory or files.inventory(target) != copied:
                    raise UnfoldError("MATERIAL_CHANGED", "Source snapshot changed before publication.")
                files.flush()
                return self._publish_text_patch(receipt, origin, current_project, checksum, diff, copied, db)

    def _publish_text_patch(self, receipt, origin, project, checksum, diff, inventory, db):
        identity = receipt["planned"]["revision_id"]
        if db.execute("SELECT 1 FROM records WHERE id=?", (identity,)).fetchone():
            raise UnfoldError("REQUEST_CONFLICT", "Planned revision identity already exists.")
        provenance = {"method": "deterministic retained text correction", "request_id": receipt["id"],
                      "base_revision": origin["id"], "base_source_sha256": origin["source_sha256"],
                      "element_id": receipt["payload"]["element_id"], "diff": diff}
        revision = {k: copy.deepcopy(origin[k]) for k in (
            "brief", "identity_version", "selected_identity", "identity_semantics", "identity_provenance",
            "limitations", "reference_id", "shared_dependencies",
        ) if k in origin}
        revision.update(id=identity, kind="revision", project_id=project["id"], base_revision=origin["id"],
                        source=receipt["staging_path"] + "/source", source_sha256=checksum,
                        artifacts=[], feedback="", feedback_target=None, text_patch=provenance)
        project = copy.deepcopy(project)
        project.update(current_revision=identity, revisions=[*project["revisions"], identity])
        result = {"request_id": receipt["id"], "receipt_id": receipt["id"], "status": "completed",
                  "project_id": project["id"], "revision_id": identity, **provenance, "source_sha256": checksum,
                  "source_files": {k: {"sha256": v["sha256"], "bytes": v["size"]} for k, v in inventory.items()},
                  "artifacts": [], "disposition": "source corrected; render explicitly, then review the changed passage"}
        self.store.put("revision", revision, db)
        self.store.put("project", project, db)
        current = {**receipt, "status": "completed", "completed_at": time.time(), "result": result}
        self.store.put("mutation_receipt", current, db)
        self.store.event("text_patched", identity, result, db)
        self.store.event("mutation_completed", receipt["id"], {"operation": "patch_text"}, db)
        return result
