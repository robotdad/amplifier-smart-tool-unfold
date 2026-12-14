## Assets and packs

```python
logo = tool.import_asset("/chosen/logo.png", role="image", rights="redistributable")
pack = tool.save_pack(
    "Team",
    {"required": "Mint arrows; accurate labels", "adaptable": "Pacing follows the explanation"},
    asset_ids=[logo["id"]],
)
version = pack["current_version"]
# Pass identity_version=version in Brief, or deliberately adopt it:
# tool.adopt_identity(revision_id, version, grant, request_id=...)
exported = tool.export_pack(version, "/chosen/team.zip")
checked = tool.inspect_pack(exported["path"])
receipt = tool.import_pack(exported["path"], expected_sha256=checked["sha256"])
```

- `assets()`, `asset(asset_id)`, `packs()` and `inspect(version_id)` discover retained
  records, hashes, resolved paths and integrity. PNG/JPEG images from the selected
  identity can be used by the agent; renderer copies are decoded/re-encoded PNGs.
- `save_pack(name, guidance, asset_ids=[], pack_id=None, prerequisites=[])` creates
  a pack or a new immutable version. `guidance` is an object (up to 20 KB), typically
  `required`, `adaptable`, `examples`. Declared unresolved prerequisites block
  creative use; resolving them requires an explicit new version. Guidance is passed
  to the model; arbitrary prose requirements are not mechanically proven.
- `duplicate_pack(pack_id, name)` creates a local variation with origin observations.
  `adopt_identity(revision_id, version_id, grant, request_id=None)` creates a new
  model-backed revision, leaving the earlier revision pinned. Dashboard Adopt uses
  an existing review allowance through `submit_refinement(identity_version=...)`.
- `update_asset(asset_id, rights=None, attribution=None)` records declarations.
  Rights are `unknown` (default), `redistributable`, or `restricted`. ZIP export
  includes only explicitly redistributable assets; everything else is listed as
  an omission. Unfold does not verify legal permission. No account, sender or user
  profile is collected or automatically included.
- `dependencies(identity)` lists retained dependents. `remove(identity)` supports
  assets, packs and generated outputs, refuses retained asset/pack dependencies,
  preserves external originals and reports missing files. Removing an output leaves
  its composition source available. Names are labels; IDs, bytes and references
  survive renaming, including names that happen to be identical.
- ZIP inspection validates a mandatory manifest, supported format, hashes, declared
  contents and safe entries before exposing a contents view. Limits: 256 entries,
  256 MiB uncompressed, 1 MiB manifest, 257 MiB archive on disk. Individual asset
  intake is limited to 256 MiB. No extraction executes scripts or installs fonts.
- Import remaps to local identities and records origin identities. Repeated identical
  imports return the previous receipt; conflicting version claims fail.
  `import_pack(..., conflict="copy")` explicitly imports a separate variation.
  Original absolute paths, credentials and library caches are excluded from ZIPs.

### Caller direction and selected identity

`Brief.identity` is composition-specific caller direction; `identity_version`
selects an immutable reusable pack. Both may be supplied:

```python
brief = Brief(
    title="Exhibition", intent="Show how routes connect",
    identity="Bright architectural maquette; no particles, bloom or glow.",
    identity_version=pack["current_version"],
)
```

For new operations, the caller string is retained unchanged. Pack selection never
overwrites or appends to it. Production receives a separate library-owned
`selected_identity={version_id, pack_id, guidance}` (null without a selection).
The operation and completed revision retain that snapshot with
`identity_semantics:"caller-plus-selected-pack-v1"` and `identity_provenance`.
These are result/request metadata, not new caller-writable Brief fields.
Each new revision resolves the chosen version once; adoption changes the selected
version/snapshot, not caller direction. Old pack rules are not concatenated.
Required pack rules and explicit caller constraints must both be met; conflicting
hard requirements must be reported as a limitation, not silently resolved by dropping
either input. No deterministic prose-conflict detector or model compliance is claimed.
Both channels require the grant's explicit context-disclosure permission.

Historical pack-backed briefs did not distinguish caller text from substituted
pack guidance. On a NEW continuation, an unmarked pack-backed base gets an empty
caller channel plus `identity_provenance.caller_identity:"unavailable"` and its
source revision ID. The ambiguous old field is not reused as caller direction;
the selected pack is resolved afresh. That unknown status remains visible on
later revisions. No lost caller prose is guessed or old record rewritten. Supply
verified recovered direction in current feedback for that operation, or explicitly
create a new brief; feedback alone does not restore the canonical historical brief.
Unmarked caller-only bases retain their text. Unknown explicit semantics or invalid
modern provenance fail with `IDENTITY_PROVENANCE_UNKNOWN`, before production.
Exact old request retries retain their original comparisons/outcomes and do not
relaunch or rewrite history, even when current prerequisites are unavailable.

## Continue a historical revision without resetting its project

Use `fork_revision(revision_id, name, *, request_id)` to byte-copy an intact retained
revision into a **new project**. It works on an older revision even when the original
project has advanced. The original head/history never move; ordinary `revise` on the
returned new revision still needs a fresh bounded grant and enforces stale-base rules.

```python
fork = tool.fork_revision(
    historical_revision_id,
    "Exact historical continuation",
    request_id="fedcba9876543210fedcba9876543210",
)
# Inspect fork["revision_id"] and its artifacts before authorized creative work.
```

CLI: `unfold call fork-revision --args fork.json`. MCP: `unfold_fork_revision`.
Manifest classifies the operation as deterministic; it neither initializes intelligence
nor calls author/render/media probing. It copies generated source/resources and the
revision's retained silent composition MP4s exactly, not flattened media in place of
editable source. New records name the original project/revision/artifacts, verified
source/file hashes and a deterministic-copy receipt. Original render metadata, checks,
model review and usage are attributed under inherited evidence—not newly performed
validation or new charges. No review grants, drafts, feedback queues or pending work
are copied. Exact brief/identity fields and legacy field absence are retained.

Same-library only, currently POSIX no-follow descriptor support required. Selected
pack/reference IDs remain same-library references and are disclosed, not exported as a
portable project archive. Copies have independent regular files, no links. Limits:
1024 source files, 32 opened directories, 512 MiB per file, 1 GiB combined source/MP4,
1 MiB JSON/record metadata, 1–8 composition MP4s, 120-second cooperative copy allowance.
Delivery-derived artifacts, unsafe paths, links/special files, missing/changed material
and unsupported generated-source entries are refused, not silently omitted.

Keep the required exact `request_id`. Equal retries return the same committed IDs,
even if the origin later becomes unavailable. Different arguments conflict. Project,
revision, artifacts and completed receipt publish atomically after checked staging.
Interrupted/pending requests fail `MUTATION_INCOMPLETE` rather than copying again;
`mutation_status(request_id)` exposes planned IDs and retained partial staging.
Concurrent equal calls can observe pending work. A partial copy is not a valid new
project, and a new request ID is not an automatic recovery from an uncertain outcome.
The private-local-store boundary does not defend against an unrestricted same-user
actor replacing files after final checks. No source is executed during the copy;
subsequent rendering still performs its normal runtime/source checks.

## Correct retained text without creative revision

`patch_text(revision_id, element_id, expected_source_sha256, expected, changes, *, request_id)`
publishes a source-only immutable revision on the same project's current head.
Use `inspect` to find the current revision/source digest and retained source path.
Supply exact before values and the fields to change, for example
`expected={"text": "Before", "line_height": 1.22}` and
`changes={"text": "Corrected text", "line_height": 1.35}`.
Only `text` and optional `line_height` on supported generated 2D text/card objects
are eligible; every supplied field must change. Existing scene validation applies.
Other scene values, animations, geometry, font/media dependencies and original
source are preserved. No private renderer imports, model grant or Agent required.

CLI: `unfold call patch-text --args patch.json`; read its `--help` for exact examples.
Keep a stable 32-hex `request_id`. The receipt records base/new source hashes and
the exact field diff. Completed exact retries return the saved result even after
the head advances; conflicting inputs fail. Interrupted/pending work is not
replayed: read `mutation_status(request_id)` for planned IDs, staging and cause.
Admission and publication both check the project head and retained source.
Historical work must first be forked if it is no longer current.

The new revision has no artifacts, inherited render/review evidence or paid usage.
Call `render(new_revision_id)` explicitly, then review the affected passage for
readability and continuity. Source correction is not rendering or visual acceptance.
This same-library POSIX operation shares fork's verified-copy resource allowances
and local-store boundary; unsupported generated markup is rejected, not regenerated.

## Footage, audio and output

`Brief(reference_id=asset_id, reference_start=seconds, cues=[...])` permits the
agent to inspect up to three footage samples relative to the composition, within
the local frame limit and explicit disclosure permissions. Sampling gaps remain unobserved; no tracking or
source authentication is claimed. Keep cue statements explicit. Existing footage
is referenced as input, never treated as proof that illustrative graphics happened.

```python
reference = tool.import_asset("/chosen/demo.mp4", role="video", mode="reference")
audio = tool.import_asset("/chosen/narration.wav", role="audio")
delivery = tool.configure_delivery(
    revision_id,
    reference_id=reference["id"],
    reference_start=2,
    audio=[{"asset_id": audio["id"], "start": 1, "offset": 0, "duration": 4, "gain": 1}],
    cues=[{"at": 1, "text": "Narration starts"}],
)
overlay = tool.render_delivery(delivery["id"], mode="overlay")
video = tool.render_delivery(delivery["id"], mode="video")
tool.export_handoff(overlay["id"], "/chosen/handoff.zip")
frames = tool.sample_output(video["id"], [1, 3, 5])
```

`configure_delivery` pins hashes and a revision. Times use composition seconds;
`reference_start + composition_time` maps to the recording. Footage scales to fit
the retained canvas (1920×1080 or 1280×720) with letterboxing. Source trimming and audio placement are explicit; no
motion tracking, cropping or region transforms are currently exposed. Up to eight
imported audio tracks can be trimmed, placed and mixed with gain 0–2. Video audio
is 48 kHz stereo AAC with limiting; reference recording audio is excluded. This
profile neither transcribes nor asks a model to listen to imported audio.

`render_delivery(..., mode="overlay")` removes the canvas background, retaining
colored shapes/images, and renders silent ProRes 4444 MOV with real alpha. The
full-frame layer starts at composition time zero. MOV playback in the browser is
not assumed. `mode="video"` composites the same layer over the selected footage
(or composition background) and includes selected audio. Both require intact source
and dependency hashes; neither uses intelligence. The output profile is explicit,
not inferred from a file extension.

`export_handoff` creates a ZIP with the chosen output, separate supplied audio and
a timing manifest with hashes. An overlay handoff never contains reference footage
or recording audio. Combined Video deliberately includes footage in its encoded
output. `sample_output` decodes 1–12 PNG frames without a model. Samples prove neither
continuous temporal quality nor audible quality. Outputs remain independently
traceable to source revision, profile, audio policy and dependency hashes.

The theme icon cycles System → Light → Dark. System is the default and follows
live operating-system appearance changes. An explicit override persists in the
browser without changing composition colors or triggering model work.

Dashboard Save invokes the browser's native save picker when available. Browsers
without that API use their normal download flow and configured destination; Unfold
does not simulate an OS chooser or invent a second destination dialog.

## JSON capability adapter

Every operation above is a public `Unfold` method. The CLI also provides
`unfold call CAPABILITY --args arguments.json` (`--args -` reads stdin).
Capability names use hyphens: `import-asset`, `save-pack`, `review-state`,
`authorize-review`, `submit-refinement`, `configure-delivery`, `render-delivery`,
`export-handoff`, and so forth. Arguments are the corresponding method's named
parameters in a JSON object. `unfold schemas` lists exact signatures, and
`unfold manifest` classifies deterministic versus model-backed capabilities.


Read `unfold call --help` for the complete JSON capability index and
`unfold call CAPABILITY --help` before invoking one. Direct command skills:

- `unfold manifest --help` — Discover available capabilities.
- `unfold schemas --help` — Prepare validated requests.
- `unfold backend-package --help` — Obtain pinned renderer dependencies.
- `unfold doctor --help` — Check local prerequisites.
- `unfold projects --help` — Find work to reopen.
- `unfold inspect --help` — Inspect retained work and integrity.
- `unfold observe --help` — Discover changes since a caller's last visit.
- `unfold rename --help` — Rename a project, pack, asset or output.
- `unfold export --help` — Copy saved media to a caller-owned directory.
- `unfold render --help` — Render retained source again without intelligence.
- `unfold feedback --help` — Retain a targeted comment without spending.
- `unfold address-feedback --help` — Link submitted feedback to its result.
- `unfold cancel --help` — Request cancellation of a synchronous creative operation.
- `unfold create --help` — Animate a new explanation.
- `unfold revise --help` — Apply a change while retaining the earlier composition.
- `unfold dashboard --help` — Open a local review workspace.
- `unfold call --help` — Invoke the JSON capability adapter.

## Optional standard MCP adapter

Install `[mcp]` and configure `unfold-mcp --library /absolute/retained-library` as a
stdio server. `unfold-mcp --help` describes the transport; no MCP dependency is
needed for the ordinary library/CLI. `ui://unfold/review` is a portable MCP App
using the same typed `unfold_*` actions as the model. Media uses bounded standard
resources, never credential-bearing browser URLs. The review needs serverTools,
serverResources and updateModelContext support from its host.

Default server mode denies model-backed creation/refinement. For those, install
`[smart,mcp]`, prepare the renderer, and explicitly enable `--allow-models` with
provider credentials supplied in the server environment. Grants remain required
per operation. Use submit-creation for owned asynchronous creation and
authorize-review plus submit-refinement for bounded follow-up. Exact request_id
retries never relaunch; closing the view never cancels accepted work. Poll
review-state and inspect cancellation/interruption rather than replaying work.

One shared view position is retained per library; drafts are revision-bound
context and grant no authority. The first portable view covers project/revision
review, retained media playback/download, notes and interval refinements, bounded
creation and job cancellation. It does not replace every standalone dashboard or
delivery control. Preview assembly is limited to 32 MiB; use export for larger
media. No MCP sampling/Tasks or browser credential configuration is provided.
