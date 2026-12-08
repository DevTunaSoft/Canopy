"""Generate the Rust differential vectors from the Python contract tests.

Run from anywhere with a Python that can import the repository package:

    python rust/canopy-shellpack/tests/tools/generate_vectors.py

The output is ``tests/vectors/shellpack_vectors.json``. It is committed, so the
Rust test needs neither Python nor a network at build time.

Every decision test in ``tests/test_c100_shellpack_loader.py`` contributes one
case. Expected verdicts come from *running* the Python loader; the refusal named
in the test's own source is then used as an independent cross-check, so a case
cannot silently drift from the test it claims to replay.
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
CRATE = HERE.parents[2]
REPO = HERE.parents[4]
TESTS = REPO / "tests" / "test_c100_shellpack_loader.py"
LOADER = REPO / "canopy_features" / "shellpack" / "loader.py"
OUTPUT = CRATE / "tests" / "vectors" / "shellpack_vectors.json"
OUTPUT_EXTENDED = CRATE / "tests" / "vectors" / "shellpack_extended_vectors.json"

sys.path.insert(0, str(REPO))

from canopy_features.shellpack import (  # noqa: E402
    EntryFact,
    EntryKind,
    Manifest,
    ManifestFile,
    OperationKind,
    PreparedPack,
    RefusalReason,
    apply,
    parse_manifest,
    prepare,
    rollback,
    verify,
)
from canopy_features.shellpack.loader import (  # noqa: E402
    MAX_FILE_BYTES,
    MAX_MANIFEST_BYTES,
)

QML = b"import QtQuick 2.15\nItem {}\n"
CARD = b"import QtQuick\nRectangle {}\n"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_fact(path: str, data: bytes, mode: int = 0o644) -> EntryFact:
    return EntryFact(
        path=path, kind=EntryKind.FILE, size=len(data), sha256=digest(data), mode=mode
    )


def manifest_document(files=None, trust="third-party", api_minimum=1):
    if files is None:
        files = [{"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"}]
    return {
        "id": "org.example.shell.demo",
        "version": "1.0.0",
        "api_minimum": api_minimum,
        "trust": trust,
        "files": files,
    }


def entry(fact: EntryFact) -> dict:
    return {
        "path": fact.path,
        "kind": fact.kind.value,
        "size": fact.size,
        "sha256": fact.sha256,
        "mode": fact.mode,
    }


def case(
    name,
    phase,
    *,
    document=None,
    raw=None,
    repeat_space=None,
    host_api_max=2,
    pack_root="/packs/demo",
    pack_entries=None,
    install_root="/state/demo",
    installed_entries=None,
    applied_paths=None,
    forged=None,
):
    if raw is None:
        raw = json.dumps(document if document is not None else manifest_document())
    manifest = {"text": raw} if repeat_space is None else {"repeat": [32, repeat_space]}
    if pack_entries is None:
        pack_entries = [file_fact("ui/Main.qml", QML)]
    return {
        "name": name,
        "phase": phase,
        "manifest": manifest,
        "host_api_max": host_api_max,
        "pack_root": pack_root,
        "install_root": install_root,
        "pack_entries": [entry(fact) for fact in pack_entries],
        "installed_entries": [entry(fact) for fact in (installed_entries or [])],
        "applied_paths": list(applied_paths or []),
        "forged": forged,
    }


def build_cases() -> list[dict]:
    cases = []
    add = cases.append

    add(case("test_valid_third_party_manifest_prepares", "prepare"))

    add(
        case(
            "test_valid_first_party_manifest_prepares",
            "prepare",
            document=manifest_document(trust="first-party"),
        )
    )

    add(case("test_parse_manifest_is_structural_only", "parse"))

    add(
        case(
            "test_parent_directory_path_escape",
            "prepare",
            document=manifest_document(
                files=[
                    {"path": "../escape.qml", "sha256": digest(QML), "mode": "0644"}
                ]
            ),
            pack_entries=[
                EntryFact("../escape.qml", EntryKind.FILE, len(QML), digest(QML))
            ],
        )
    )

    for name, bad_path in [
        ("test_absolute_path_escape", "/etc/passwd"),
        ("test_backslash_path_escape", "ui\\Main.qml"),
        ("test_drive_letter_path_escape", "C:/Windows/Main.qml"),
        ("test_dot_segment_path_escape", "ui/./Main.qml"),
    ]:
        add(
            case(
                name,
                "prepare",
                document=manifest_document(
                    files=[{"path": bad_path, "sha256": digest(QML), "mode": "0644"}]
                ),
            )
        )

    add(
        case(
            "test_symlink_in_pack_is_refused_even_when_unlisted",
            "prepare",
            pack_entries=[
                file_fact("ui/Main.qml", QML),
                EntryFact("docs/link", EntryKind.SYMLINK),
            ],
        )
    )

    add(
        case(
            "test_non_regular_pack_entry_is_refused",
            "prepare",
            pack_entries=[EntryFact("ui/Main.qml", EntryKind.OTHER, len(QML))],
        )
    )

    add(case("test_missing_pack_file_is_refused", "prepare", pack_entries=[]))

    add(
        case(
            "test_oversize_pack_file_is_refused",
            "prepare",
            pack_entries=[
                EntryFact(
                    "ui/Main.qml", EntryKind.FILE, MAX_FILE_BYTES + 1, digest(QML)
                )
            ],
        )
    )

    files = []
    entries = []
    for index in range(9):
        data = bytes([index]) * 1_000_000
        path = "ui/Part%d.qml" % index
        files.append({"path": path, "sha256": digest(data), "mode": "0644"})
        entries.append(file_fact(path, data))
    add(
        case(
            "test_oversize_pack_total_is_refused",
            "prepare",
            document=manifest_document(files=files),
            pack_entries=entries,
        )
    )

    add(
        case(
            "test_digest_mismatch_is_refused",
            "prepare",
            pack_entries=[file_fact("ui/Main.qml", CARD)],
        )
    )

    add(
        case(
            "test_missing_digest_is_refused",
            "prepare",
            document=manifest_document(
                files=[{"path": "ui/Main.qml", "mode": "0644"}]
            ),
        )
    )

    add(
        case(
            "test_malformed_digest_is_refused",
            "prepare",
            document=manifest_document(
                files=[{"path": "ui/Main.qml", "sha256": "ABC123", "mode": "0644"}]
            ),
        )
    )

    add(
        case(
            "test_malformed_mode_is_refused",
            "prepare",
            document=manifest_document(
                files=[{"path": "ui/Main.qml", "sha256": digest(QML), "mode": "644"}]
            ),
        )
    )

    add(
        case(
            "test_execute_bit_on_qml_from_untrusted_pack_is_refused",
            "prepare",
            document=manifest_document(
                files=[{"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0755"}]
            ),
        )
    )

    add(
        case(
            "test_execute_bit_on_qml_from_first_party_pack_is_allowed",
            "prepare",
            document=manifest_document(
                trust="first-party",
                files=[
                    {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0755"}
                ],
            ),
        )
    )

    add(
        case(
            "test_api_minimum_above_host_maximum_is_refused",
            "prepare",
            document=manifest_document(api_minimum=3),
            host_api_max=2,
        )
    )

    add(
        case(
            "test_invalid_trust_value_is_refused",
            "prepare",
            document=manifest_document(trust="trusted"),
        )
    )

    capability = manifest_document()
    capability["capabilities"] = ["spawn"]
    add(
        case(
            "test_capability_claiming_unknown_field_is_refused",
            "prepare",
            document=capability,
        )
    )

    add(
        case(
            "test_capability_claim_inside_file_entry_is_refused",
            "prepare",
            document=manifest_document(
                files=[
                    {
                        "path": "ui/Main.qml",
                        "sha256": digest(QML),
                        "mode": "0644",
                        "exec": "sh -c payload",
                    }
                ]
            ),
        )
    )

    benign = manifest_document()
    benign["author"] = "someone"
    add(
        case("test_benign_unknown_field_is_refused", "prepare", document=benign)
    )

    missing = manifest_document()
    del missing["version"]
    add(
        case("test_missing_required_field_is_refused", "prepare", document=missing)
    )

    duplicate_key = json.dumps(manifest_document())[:-1] + ', "trust": "first-party"}'
    add(
        case(
            "test_duplicate_json_key_is_refused",
            "prepare",
            raw=duplicate_key,
        )
    )

    add(
        case(
            "test_duplicate_declared_path_is_refused",
            "prepare",
            document=manifest_document(
                files=[
                    {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"},
                    {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"},
                ]
            ),
        )
    )

    add(
        case(
            "test_oversize_manifest_is_refused",
            "prepare",
            repeat_space=MAX_MANIFEST_BYTES + 1,
            pack_entries=[],
        )
    )

    add(
        case(
            "test_non_object_manifest_is_refused",
            "prepare",
            raw="[]",
            pack_entries=[],
        )
    )

    two_files = [
        {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"},
        {"path": "ui/widgets/Card.qml", "sha256": digest(CARD), "mode": "0600"},
    ]
    two_entries = [
        file_fact("ui/Main.qml", QML),
        file_fact("ui/widgets/Card.qml", CARD),
    ]

    add(
        case(
            "test_apply_plan_is_data_and_creates_nothing",
            "apply",
            document=manifest_document(files=two_files),
            pack_entries=two_entries,
            install_root="/tmp/canopy-vectors/installed",
        )
    )

    add(case("test_apply_is_deterministic", "apply"))

    forged_manifest = {
        "pack_id": "org.example.shell.demo",
        "version": "1.0.0",
        "api_minimum": 1,
        "trust": "third-party",
        "files": [{"path": "ui/Main.qml", "sha256": digest(QML), "mode": 0o755}],
    }
    add(
        case(
            "test_forged_prepared_cannot_bypass_executable_qml_policy",
            "apply",
            forged={
                "manifest": forged_manifest,
                "pack_root": "/packs/demo",
                "install_root": "/state/demo",
                "host_api_max": 2,
            },
        )
    )

    default_installed = [
        EntryFact("ui/Main.qml", EntryKind.FILE, len(QML), digest(QML), 0o100644),
        EntryFact("ui", EntryKind.DIRECTORY),
    ]
    add(
        case(
            "test_verify_accepts_exactly_matching_tree",
            "verify",
            installed_entries=default_installed,
        )
    )

    add(
        case(
            "test_verify_fails_closed_on_extra_installed_file",
            "verify",
            installed_entries=[
                file_fact("ui/Main.qml", QML),
                file_fact("ui/Injected.qml", b"import QtQuick\nItem {}\n"),
            ],
        )
    )

    add(
        case(
            "test_verify_fails_on_missing_file",
            "verify",
            installed_entries=[],
        )
    )

    add(
        case(
            "test_verify_fails_on_changed_digest",
            "verify",
            installed_entries=[file_fact("ui/Main.qml", CARD)],
        )
    )

    add(
        case(
            "test_verify_fails_on_changed_mode",
            "verify",
            installed_entries=[file_fact("ui/Main.qml", QML, mode=0o600)],
        )
    )

    add(
        case(
            "test_verify_fails_on_symlinked_install",
            "verify",
            installed_entries=[EntryFact("ui/Main.qml", EntryKind.SYMLINK)],
        )
    )

    add(
        case(
            "test_rollback_computes_inverse_operations",
            "rollback",
            document=manifest_document(files=two_files),
            pack_entries=two_entries,
            installed_entries=two_entries,
            applied_paths=["ui/Main.qml", "ui/widgets/Card.qml"],
        )
    )

    add(
        case(
            "test_rollback_refuses_to_delete_unowned_path",
            "rollback",
            document=manifest_document(files=two_files),
            pack_entries=two_entries,
            installed_entries=[
                file_fact("ui/Main.qml", QML),
                file_fact("notes.txt", b"user data"),
            ],
            applied_paths=["ui/Main.qml", "notes.txt"],
        )
    )

    add(
        case(
            "test_rollback_refuses_modified_file",
            "rollback",
            document=manifest_document(files=two_files),
            pack_entries=two_entries,
            installed_entries=[file_fact("ui/Main.qml", CARD)],
            applied_paths=["ui/Main.qml"],
        )
    )

    add(
        case(
            "test_rollback_never_plans_removal_of_unowned_installed_file",
            "rollback",
            document=manifest_document(files=two_files),
            pack_entries=two_entries,
            installed_entries=[
                file_fact("ui/Main.qml", QML),
                file_fact("ui/extra.txt", b"keep me"),
            ],
            applied_paths=["ui/Main.qml"],
        )
    )

    return cases


def build_extended_cases() -> list[dict]:
    """Edge cases around the schema, path rules and phase boundaries.

    These are not in the Python test file; they exist to probe the exact
    grammar the port had to re-implement by hand. Expected verdicts still come
    from running the Python loader.
    """

    cases = []
    add = cases.append

    def doc(**kwargs):
        document = manifest_document(
            files=kwargs.get("files"),
            trust=kwargs.get("trust", "third-party"),
            api_minimum=kwargs.get("api_minimum", 1),
        )
        if "id" in kwargs:
            document["id"] = kwargs["id"]
        if "version" in kwargs:
            document["version"] = kwargs["version"]
        return document

    def one_file(**overrides):
        entry = {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"}
        entry.update(overrides)
        return entry

    long_id = "a" * 62 + "." + "b" * 63 + ".c"
    add(case("ext_id_128_chars", "parse", document=doc(id=long_id)))
    add(case("ext_id_129_chars", "parse", document=doc(id="a" * 63 + "." + "b" * 63 + ".c")))
    add(case("ext_id_uppercase", "parse", document=doc(id="Org.example.demo")))
    add(case("ext_id_two_labels", "parse", document=doc(id="org.example")))
    add(case("ext_id_empty_label", "parse", document=doc(id="org..demo")))
    add(case("ext_id_leading_digit_label", "parse", document=doc(id="org.1demo.x")))
    add(case("ext_version_max", "parse", document=doc(version="999999.999999.999999")))
    add(case("ext_version_seven_digits", "parse", document=doc(version="1000000.0.0")))
    add(case("ext_version_leading_zero", "parse", document=doc(version="01.0.0")))
    add(case("ext_version_two_parts", "parse", document=doc(version="1.0")))
    add(case("ext_api_zero", "parse", document=doc(api_minimum=0)))
    add(case("ext_api_10000", "parse", document=doc(api_minimum=10000)))
    add(case("ext_api_10001", "parse", document=doc(api_minimum=10001)))
    add(case("ext_api_float", "parse", document=doc(api_minimum=1.0)))
    add(case("ext_api_true", "parse", document=doc(api_minimum=True)))
    add(case("ext_api_string", "parse", document=doc(api_minimum="1")))
    add(case("ext_api_huge_integer", "parse", document=doc(api_minimum=10**20)))
    add(case("ext_trust_case", "parse", document=doc(trust="First-Party")))
    add(case("ext_trust_null", "parse", document={**doc(), "trust": None}))
    add(case("ext_files_empty", "parse", document=doc(files=[])))
    add(
        case(
            "ext_files_257",
            "parse",
            document=doc(
                files=[one_file(path="ui/F%d.qml" % index) for index in range(257)]
            ),
        )
    )
    add(case("ext_files_object", "parse", document={**doc(), "files": {}}))
    add(case("ext_file_missing_path", "parse", document=doc(files=[{"sha256": digest(QML), "mode": "0644"}])))
    add(case("ext_file_missing_mode", "parse", document=doc(files=[{"path": "ui/Main.qml", "sha256": digest(QML)}])))
    add(case("ext_file_missing_sha", "parse", document=doc(files=[{"path": "ui/Main.qml", "mode": "0644"}])))
    add(case("ext_file_extra_benign", "parse", document=doc(files=[one_file(author="x")])))
    add(case("ext_file_extra_exec", "parse", document=doc(files=[one_file(exec="sh")])))
    add(case("ext_mode_zero", "parse", document=doc(files=[one_file(mode="0000")])))
    add(case("ext_mode_five_chars", "parse", document=doc(files=[one_file(mode="06444")])))
    add(case("ext_mode_eight", "parse", document=doc(files=[one_file(mode="0844")])))
    add(case("ext_digest_uppercase", "parse", document=doc(files=[one_file(sha256=digest(QML).upper())])))
    add(case("ext_digest_null", "parse", document=doc(files=[one_file(sha256=None)])))
    add(case("ext_digest_short", "parse", document=doc(files=[one_file(sha256="ab")])))
    add(case("ext_missing_files_field", "parse", document={key: value for key, value in doc().items() if key != "files"}))
    add(
        case(
            "ext_missing_id_and_version",
            "parse",
            document={key: value for key, value in doc().items() if key not in ("id", "version")},
        )
    )
    add(case("ext_extra_cap_hooks", "parse", document={**doc(), "hooks": []}))
    add(case("ext_extra_cap_camel", "parse", document={**doc(), "execHook": "x"}))
    add(case("ext_extra_cap_dotted", "parse", document={**doc(), "my.permissions": []}))
    add(case("ext_extra_benign_author", "parse", document={**doc(), "author": "x"}))
    add(case("ext_extra_unicode_key", "parse", document={**doc(), "café": 1}))
    add(
        case(
            "ext_duplicate_nested_key",
            "parse",
            raw='{"id":"org.example.demo","version":"1.0.0","api_minimum":1,'
            '"trust":"third-party","files":[{"path":"ui/Main.qml","path":"ui/Main.qml",'
            '"sha256":"' + digest(QML) + '","mode":"0644"}]}',
        )
    )
    add(case("ext_nan_constant", "parse", raw='{"id":NaN}'))
    add(case("ext_trailing_comma", "parse", raw='{"id":"org.example.demo",}'))
    add(case("ext_bom", "parse", raw="\ufeff" + json.dumps(doc())))
    add(case("ext_escaped_unicode_id", "parse", raw=json.dumps(doc()).replace("shell", "sh\\u0065ll")))
    add(case("ext_id_raw_unicode", "parse", document=doc(id="org.example.shéll")))
    add(case("ext_plus_number", "parse", raw='{"api_minimum":+1}'))
    add(case("ext_baseline_valid", "parse", raw=json.dumps(doc())))

    add(case("ext_path_dot_hidden", "parse", document=doc(files=[one_file(path=".hidden")])))
    add(case("ext_path_underscore", "parse", document=doc(files=[one_file(path="_x/y.qml")])))
    add(case("ext_path_dotdot_middle", "parse", document=doc(files=[one_file(path="a/../b")])))
    add(case("ext_path_double_slash", "parse", document=doc(files=[one_file(path="a//b")])))
    add(
        case(
            "ext_path_240_chars",
            "parse",
            document=doc(files=[one_file(path="a" * 64 + "/" + "b" * 64 + "/" + "c" * 64 + "/" + "d" * 45)]),
        )
    )
    add(
        case(
            "ext_path_241_chars",
            "parse",
            document=doc(files=[one_file(path="a" * 64 + "/" + "b" * 64 + "/" + "c" * 64 + "/" + "d" * 46)]),
        )
    )
    add(case("ext_path_part_65", "parse", document=doc(files=[one_file(path="a" * 65)])))
    add(case("ext_path_space", "parse", document=doc(files=[one_file(path="ui/Main copy.qml")])))
    add(case("ext_path_tab", "parse", document=doc(files=[one_file(path="ui/Main\t.qml")])))
    add(case("ext_path_unicode", "parse", document=doc(files=[one_file(path="üi/Main.qml")])))

    add(case("ext_root_relative", "prepare", pack_root="packs/demo"))
    add(case("ext_root_double_slash", "prepare", pack_root="//server/share"))
    add(case("ext_root_drive_bare", "prepare", pack_root="C:"))
    add(case("ext_root_drive_root", "prepare", pack_root="C:/"))
    add(case("ext_root_dotdot", "prepare", pack_root="/packs/../demo"))
    add(case("ext_root_install_inside", "prepare", install_root="/packs/demo/installed"))
    add(case("ext_root_install_equal", "prepare", install_root="/packs/demo"))
    add(case("ext_host_zero", "prepare", host_api_max=0))
    add(case("ext_host_10001", "prepare", host_api_max=10001))
    add(case("ext_host_10000", "prepare", host_api_max=10000))
    add(
        case(
            "ext_symlink_entry",
            "prepare",
            pack_entries=[file_fact("ui/Main.qml", QML), EntryFact("ui/link", EntryKind.SYMLINK)],
        )
    )
    add(
        case(
            "ext_other_entry",
            "prepare",
            pack_entries=[file_fact("ui/Main.qml", QML), EntryFact("ui/fifo", EntryKind.OTHER)],
        )
    )
    add(
        case(
            "ext_declared_is_directory",
            "prepare",
            pack_entries=[EntryFact("ui/Main.qml", EntryKind.DIRECTORY)],
        )
    )
    add(case("ext_size_exact_max", "prepare", pack_entries=[EntryFact("ui/Main.qml", EntryKind.FILE, MAX_FILE_BYTES, digest(QML))]))
    add(case("ext_size_over_max", "prepare", pack_entries=[EntryFact("ui/Main.qml", EntryKind.FILE, MAX_FILE_BYTES + 1, digest(QML))]))

    total_files = []
    total_entries = []
    for index in range(8):
        path = "ui/Part%d.qml" % index
        total_files.append({"path": path, "sha256": digest(QML), "mode": "0644"})
        total_entries.append(EntryFact(path, EntryKind.FILE, MAX_FILE_BYTES, digest(QML)))
    add(case("ext_total_exact", "prepare", document=doc(files=total_files), pack_entries=total_entries))
    over_files = []
    over_entries = []
    for index in range(9):
        path = "ui/Part%d.qml" % index
        over_files.append({"path": path, "sha256": digest(QML), "mode": "0644"})
        over_entries.append(EntryFact(path, EntryKind.FILE, 1_000_000, digest(QML)))
    add(
        case(
            "ext_total_over",
            "prepare",
            document=doc(files=over_files),
            pack_entries=over_entries,
        )
    )

    add(case("ext_entry_bad_digest", "prepare", pack_entries=[EntryFact("ui/Main.qml", EntryKind.FILE, len(QML), "NOPE")]))
    add(case("ext_entry_bad_mode", "prepare", pack_entries=[EntryFact("ui/Main.qml", EntryKind.FILE, len(QML), digest(QML), 0x10000)]))
    add(
        case(
            "ext_entry_duplicate",
            "prepare",
            pack_entries=[file_fact("ui/Main.qml", QML), file_fact("ui/Main.qml", QML)],
        )
    )
    add(case("ext_entry_bad_path", "prepare", pack_entries=[EntryFact("../x", EntryKind.FILE, 1, digest(QML))]))
    add(case("ext_exec_qml_uppercase_suffix", "prepare", document=doc(files=[one_file(path="ui/Main.QML", mode="0755")])))
    add(case("ext_exec_non_qml", "prepare", document=doc(files=[one_file(path="ui/main.js", mode="0755")]), pack_entries=[file_fact("ui/main.js", QML)]))
    add(case("ext_api_equal_host", "prepare", document=doc(api_minimum=2), host_api_max=2))
    add(case("ext_api_above_by_one", "prepare", document=doc(api_minimum=2), host_api_max=1))

    two_files = [
        {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"},
        {"path": "ui/widgets/Card.qml", "sha256": digest(CARD), "mode": "0600"},
    ]
    two_entries = [file_fact("ui/Main.qml", QML), file_fact("ui/widgets/Card.qml", CARD)]
    add(
        case(
            "ext_verify_extra_directory",
            "verify",
            installed_entries=[file_fact("ui/Main.qml", QML), EntryFact("ui", EntryKind.DIRECTORY)],
        )
    )
    add(
        case(
            "ext_verify_extra_symlink",
            "verify",
            installed_entries=[file_fact("ui/Main.qml", QML), EntryFact("ui/link", EntryKind.SYMLINK)],
        )
    )
    add(
        case(
            "ext_verify_owned_directory",
            "verify",
            installed_entries=[EntryFact("ui/Main.qml", EntryKind.DIRECTORY)],
        )
    )
    add(
        case(
            "ext_verify_mode_with_type_bits",
            "verify",
            installed_entries=[EntryFact("ui/Main.qml", EntryKind.FILE, len(QML), digest(QML), 0o100644)],
        )
    )
    add(
        case(
            "ext_verify_mode_extra_bits",
            "verify",
            installed_entries=[EntryFact("ui/Main.qml", EntryKind.FILE, len(QML), digest(QML), 0o4755)],
        )
    )
    add(
        case(
            "ext_rollback_unsafe_journal",
            "rollback",
            document=doc(files=two_files),
            pack_entries=two_entries,
            applied_paths=["../escape"],
            installed_entries=two_entries,
        )
    )
    add(
        case(
            "ext_rollback_absent_file",
            "rollback",
            document=doc(files=two_files),
            pack_entries=two_entries,
            applied_paths=["ui/Main.qml"],
            installed_entries=[],
        )
    )
    add(
        case(
            "ext_rollback_duplicate_journal",
            "rollback",
            document=doc(files=two_files),
            pack_entries=two_entries,
            applied_paths=["ui/Main.qml", "ui/Main.qml"],
            installed_entries=two_entries,
        )
    )
    add(
        case(
            "ext_rollback_directory_entry",
            "rollback",
            document=doc(files=two_files),
            pack_entries=two_entries,
            applied_paths=["ui/Main.qml"],
            installed_entries=[EntryFact("ui/Main.qml", EntryKind.DIRECTORY)],
        )
    )

    return cases


def entries_from(raw_entries):
    return [
        EntryFact(
            path=item["path"],
            kind=EntryKind(item["kind"]),
            size=item["size"],
            sha256=item["sha256"],
            mode=item["mode"],
        )
        for item in raw_entries
    ]


def manifest_bytes(spec: dict) -> bytes:
    if "text" in spec:
        return spec["text"].encode("utf-8")
    byte, count = spec["repeat"]
    return bytes([byte]) * count


def evaluate(case: dict):
    if case["forged"] is not None:
        forged = case["forged"]
        manifest = forged["manifest"]
        prepared = PreparedPack(
            manifest=Manifest(
                pack_id=manifest["pack_id"],
                version=manifest["version"],
                api_minimum=manifest["api_minimum"],
                trust=manifest["trust"],
                files=tuple(
                    ManifestFile(
                        path=item["path"],
                        sha256=item["sha256"],
                        mode=item["mode"],
                    )
                    for item in manifest["files"]
                ),
            ),
            pack_root=forged["pack_root"],
            install_root=forged["install_root"],
            host_api_max=forged["host_api_max"],
        )
        return apply(prepared)

    raw = manifest_bytes(case["manifest"])
    if case["phase"] == "parse":
        return parse_manifest(raw)

    prepared = prepare(
        raw,
        host_api_max=case["host_api_max"],
        pack_root=case["pack_root"],
        install_root=case["install_root"],
        pack_entries=entries_from(case["pack_entries"]),
    )
    if not prepared.ok or case["phase"] == "prepare":
        return prepared
    if case["phase"] == "apply":
        return apply(prepared.prepared)
    if case["phase"] == "verify":
        return verify(
            prepared.prepared,
            installed_entries=entries_from(case["installed_entries"]),
        )
    if case["phase"] == "rollback":
        return rollback(
            prepared.prepared,
            applied_paths=case["applied_paths"],
            installed_entries=entries_from(case["installed_entries"]),
        )
    raise AssertionError("unknown phase %r" % (case["phase"],))


def serialise_operations(operations) -> list[dict]:
    return [
        {
            "kind": operation.kind.value,
            "path": operation.path,
            "source": operation.source,
            "sha256": operation.sha256,
            "mode": operation.mode,
        }
        for operation in operations
    ]


def test_refusals() -> dict[str, set[str]]:
    tree = ast.parse(TESTS.read_text(encoding="utf-8"))
    found: dict[str, set[str]] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        for item in node.body:
            if not isinstance(item, ast.FunctionDef) or not item.name.startswith("test_"):
                continue
            reasons = {
                attribute.attr
                for attribute in ast.walk(item)
                if isinstance(attribute, ast.Attribute)
                and isinstance(attribute.value, ast.Name)
                and attribute.value.id == "RefusalReason"
            }
            found[item.name] = reasons
    return found


def write_fixture(path: Path, cases: list[dict], source: str) -> int:
    for case in cases:
        result = evaluate(case)
        case["expected"] = {
            "ok": result.ok,
            "reason": result.reason.value if result.reason is not None else None,
            "operations": serialise_operations(result.operations),
        }
    payload = {
        "source": source,
        "py_loader_sha256": hashlib.sha256(LOADER.read_bytes()).hexdigest(),
        "case_count": len(cases),
        "cases": cases,
    }
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8"
    )
    refusals = sum(1 for case in cases if not case["expected"]["ok"])
    print(
        "wrote %s: %d cases (%d refusals, %d accepted)"
        % (path, len(cases), refusals, len(cases) - refusals)
    )
    return len(cases)


def main() -> int:
    cases = build_cases()
    declared = test_refusals()
    purity = "test_module_imports_no_shell_process_clock_network_or_random"
    decision_tests = set(declared) - {purity}
    covered = {case["name"] for case in cases}
    if covered != decision_tests:
        missing = sorted(decision_tests - covered)
        extra = sorted(covered - decision_tests)
        raise SystemExit(
            "case table does not match the test suite: missing=%r extra=%r"
            % (missing, extra)
        )

    for case in cases:
        result = evaluate(case)
        expected = {
            "ok": result.ok,
            "reason": result.reason.value if result.reason is not None else None,
            "operations": serialise_operations(result.operations),
        }
        named = declared[case["name"]]
        if expected["ok"]:
            if named:
                raise SystemExit(
                    "%s produced ok but the test names %r"
                    % (case["name"], sorted(named))
                )
        else:
            if named != {expected["reason"]}:
                raise SystemExit(
                    "%s produced %s but the test names %r"
                    % (case["name"], expected["reason"], sorted(named))
                )
        case["expected"] = expected

    payload = {
        "source": "tests/test_c100_shellpack_loader.py",
        "py_loader_sha256": hashlib.sha256(LOADER.read_bytes()).hexdigest(),
        "case_count": len(cases),
        "cases": cases,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8"
    )
    refusals = sum(1 for case in cases if not case["expected"]["ok"])
    print(
        "wrote %s: %d cases (%d refusals, %d accepted)"
        % (OUTPUT, len(cases), refusals, len(cases) - refusals)
    )

    write_fixture(
        OUTPUT_EXTENDED,
        build_extended_cases(),
        "synthetic edge matrix, verdicts from canopy_features/shellpack/loader.py",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
