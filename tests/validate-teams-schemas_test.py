import copy
import json
import os
import re
from typing import Any, cast
import pytest
from jsonschema import Draft7Validator, FormatChecker, exceptions
from jsonschema.validators import validator_for

REPO_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), os.pardir))
TEAMS_DIR = os.path.join(REPO_ROOT, "teams")
V131_SCHEMA_PATH = os.path.join(TEAMS_DIR, "v1.31", "MicrosoftTeams.schema.json")
PUBLISHED_PREFIX = "https://developer.microsoft.com/json-schemas/"

_UNICODE_PROPERTY_NAME_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_=:-]*)\}")


def find_json_files(root_dir):
    """Yield all .json file paths under *root_dir* in sorted order."""
    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames.sort()
        for filename in sorted(filenames):
            if filename.endswith(".json"):
                yield os.path.join(dirpath, filename)


def _load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as exc:
            pytest.fail(f"Invalid JSON in {path}: {exc}")


def _extract_refs(node):
    """Yield all $ref strings in *node*."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                yield value
            else:
                yield from _extract_refs(value)
    elif isinstance(node, list):
        for item in node:
            yield from _extract_refs(item)


def _is_teams_schema_file(path):
    """Return True if *path* is a Teams JSON Schema (by filename or '$schema' dialect)."""
    if path.endswith(".schema.json"):
        return True
    doc = _load_json(path)
    if not isinstance(doc, dict):
        return False
    schema_uri = doc.get("$schema")
    return isinstance(schema_uri, str) and (
        schema_uri.startswith("http://json-schema.org/")
        or schema_uri.startswith("https://json-schema.org/")
    )


def _resolve_ref(doc, base_dir, ref, repo_root=REPO_ROOT):
    """Return True if *ref* resolves locally ('#', relative file, or published repo URL)."""
    if ref.startswith("#"):
        return _resolve_json_pointer(doc, ref)
    file_part, _, frag = ref.partition("#")
    if file_part.startswith(PUBLISHED_PREFIX):
        rel_path = file_part[len(PUBLISHED_PREFIX) :]
        target_path = os.path.normpath(os.path.join(repo_root, rel_path))
        if not target_path.startswith(repo_root + os.sep):
            return False
    elif file_part.startswith("http://") or file_part.startswith("https://"):
        return False
    else:
        target_path = os.path.normpath(os.path.join(base_dir, file_part))
    if not os.path.isfile(target_path):
        return False
    if not frag:
        return True
    target_doc = _load_json(target_path)
    return _resolve_json_pointer(target_doc, "#" + frag)


def _resolve_json_pointer(doc, ref):
    """Return True if *ref* ('#' or '#/...') resolves inside *doc*."""
    if ref == "#":
        return True
    if not ref.startswith("#/"):
        return False
    current = doc
    for raw_part in ref[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return False
    return True


def _normalize_ecma_unicode_regex(pattern):
    """Normalize valid ECMA-262 \\p{...}/\\P{...} escapes for Python re while rejecting \\a."""
    out = []
    i = 0
    n = len(pattern)
    in_class = False
    while i < n:
        ch = pattern[i]
        if ch == "\\":
            if i + 1 >= n:
                out.append(ch)
                i += 1
                continue
            nxt = pattern[i + 1]
            if nxt == "a":
                raise ValueError("Non-ECMA '\\a' escape in regex; use '\\u0007'")
            if nxt in ("p", "P"):
                match = _UNICODE_PROPERTY_NAME_RE.match(pattern, i + 2)
                if match:
                    if in_class and out and out[-1] == "-":
                        out[-1] = "\\-"
                    out.append("a")
                    i = match.end()
                    if in_class and i < n and pattern[i] == "-":
                        out.append("\\-")
                        i += 1
                    continue
            out.append(pattern[i : i + 2])
            i += 2
            continue
        if ch == "[" and not in_class:
            in_class = True
        elif ch == "]" and in_class:
            in_class = False
        out.append(ch)
        i += 1
    return "".join(out)


def _make_unicode_aware_format_checker(base_checker):
    """Build a FormatChecker whose 'regex' check supports ECMA-262 \\p{...} escapes
    while still rejecting invalid regex syntax and non-ECMA \\a escapes."""
    checker = FormatChecker(formats=base_checker.checkers.keys())
    for name, (func, raises) in base_checker.checkers.items():
        if name != "regex":
            checker.checks(name, raises=raises)(func)

    @checker.checks("regex", raises=(re.error, ValueError))
    def _is_ecma_or_unicode_regex(instance):
        if not isinstance(instance, str):
            return True
        normalized = _normalize_ecma_unicode_regex(instance)
        re.compile(normalized)
        return True

    return checker


def _minimal_v131_manifest():
    """Return a minimal valid Microsoft Teams v1.31 app manifest."""
    return {
        "$schema": "https://developer.microsoft.com/json-schemas/teams/v1.31/MicrosoftTeams.schema.json",
        "manifestVersion": "1.31",
        "version": "1.0.0",
        "id": "12345678-1234-1234-1234-1234567890ab",
        "developer": {
            "name": "Contoso",
            "websiteUrl": "https://contoso.example.com",
            "privacyUrl": "https://contoso.example.com/privacy",
            "termsOfUseUrl": "https://contoso.example.com/terms",
        },
        "name": {
            "short": "Contoso App",
        },
        "description": {
            "short": "Short description for Contoso App.",
            "full": "Full description for Contoso App.",
        },
        "icons": {
            "outline": "outline.png",
            "color": "color.png",
        },
        "accentColor": "#4464EE",
    }


def _make_static_tab(entity_id="tab1"):
    return {
        "entityId": entity_id,
        "name": f"Tab {entity_id}",
        "contentUrl": "https://contoso.example.com/tab",
        "scopes": ["personal"],
    }


def _make_bot():
    return {
        "botId": "abcdef01-2345-6789-abcd-ef0123456789",
        "scopes": ["personal", "team", "groupChat", "copilot"],
    }


def _make_agent_connector(auth):
    return {
        "id": "connector1",
        "displayName": "Contoso MCP",
        "description": "Contoso MCP server connector",
        "toolSource": {
            "remoteMcpServer": {
                "mcpServerUrl": "https://contoso.example.com/mcp",
                "authorization": auth,
            }
        },
    }


def _set_nested(doc, path, value):
    """Return a deep copy of *doc* with *path* (tuple of keys/indices) set to *value*."""
    clone = copy.deepcopy(doc)
    cur = clone
    for key in path[:-1]:
        cur = cur[key]
    cur[path[-1]] = value
    return clone


def _del_nested(doc, path):
    """Return a deep copy of *doc* with *path* (tuple of keys/indices) removed."""
    clone = copy.deepcopy(doc)
    cur = clone
    for key in path[:-1]:
        cur = cur[key]
    del cur[path[-1]]
    return clone


def _versions_with_xll_pattern():
    """Return all Teams versions that define extensionXllCustomFunctions.fileName.pattern."""
    versions = []
    for d in sorted(os.listdir(TEAMS_DIR)):
        schema_path = os.path.join(TEAMS_DIR, d, "MicrosoftTeams.schema.json")
        if not os.path.isfile(schema_path):
            continue
        doc = _load_json(schema_path)
        xll = doc.get("definitions", {}).get("extensionXllCustomFunctions", {})
        if xll.get("properties", {}).get("fileName", {}).get("pattern") is not None:
            versions.append(d)
    return versions


ALL_TEAMS_JSON_FILES = list(find_json_files(TEAMS_DIR))
ALL_TEAMS_SCHEMA_FILES = [p for p in ALL_TEAMS_JSON_FILES if _is_teams_schema_file(p)]
V131_SCHEMA = _load_json(V131_SCHEMA_PATH)


def _v131_validator():
    cls = validator_for(V131_SCHEMA)
    return cls(V131_SCHEMA)


# ---------------------------------------------------------------------------
# 1. Schema-wide structural & regression checks across teams/
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "json_file", ALL_TEAMS_JSON_FILES, ids=lambda p: os.path.relpath(p, REPO_ROOT)
)
def test_teams_json_files_parse_cleanly(json_file):
    doc = _load_json(json_file)
    assert isinstance(doc, (dict, list)), f"{json_file} must parse as a JSON object or array"


@pytest.mark.parametrize(
    "json_file", ALL_TEAMS_SCHEMA_FILES, ids=lambda p: os.path.relpath(p, REPO_ROOT)
)
def test_teams_schemas_declare_dialect(json_file):
    doc = _load_json(json_file)
    assert isinstance(doc, dict), f"{json_file} must have a JSON object root"
    assert isinstance(doc.get("$schema"), str) and doc["$schema"], (
        f"{json_file} must declare a non-empty '$schema'"
    )


@pytest.mark.parametrize(
    "json_file", ALL_TEAMS_SCHEMA_FILES, ids=lambda p: os.path.relpath(p, REPO_ROOT)
)
def test_teams_schemas_pass_check_schema(json_file):
    """Validate metaschema conformance across all Teams schemas with \\p{...}-aware regex check."""
    doc = _load_json(json_file)
    cls = validator_for(doc)
    meta_cls = validator_for(cls.META_SCHEMA, default=cls)
    checker = _make_unicode_aware_format_checker(meta_cls.FORMAT_CHECKER)
    try:
        # jsonschema's Validator Protocol omits format_checker in its stub even though concrete validators accept it.
        cast(Any, cls).check_schema(doc, format_checker=checker)
    except exceptions.SchemaError as exc:
        pytest.fail(f"{json_file} failed {cls.__name__}.check_schema: {exc.message}")


@pytest.mark.parametrize(
    "json_file", ALL_TEAMS_SCHEMA_FILES, ids=lambda p: os.path.relpath(p, REPO_ROOT)
)
def test_teams_refs_resolve(json_file):
    doc = _load_json(json_file)
    base_dir = os.path.dirname(json_file)
    for ref in _extract_refs(doc):
        assert _resolve_ref(doc, base_dir, ref), f"Broken or unresolved $ref in {json_file}: {ref}"


@pytest.mark.parametrize("version_dir", _versions_with_xll_pattern())
def test_xll_filename_regex_avoids_invalid_bell_escape(version_dir):
    """Regression guard for #477: '\\a' in pattern breaks regex compilers like jsonschema-jv."""
    schema_path = os.path.join(TEAMS_DIR, version_dir, "MicrosoftTeams.schema.json")
    doc = _load_json(schema_path)
    pattern = doc["definitions"]["extensionXllCustomFunctions"]["properties"]["fileName"]["pattern"]
    assert "\\a" not in pattern, f"{schema_path} contains invalid '\\a' escape in regex: {pattern}"
    re.compile(pattern)


# ---------------------------------------------------------------------------
# 2. Positive payload tests against teams/v1.31/MicrosoftTeams.schema.json
# ---------------------------------------------------------------------------


def test_v131_uses_draft7_validator():
    assert validator_for(V131_SCHEMA) is Draft7Validator


def test_v131_minimal_manifest_valid():
    errors = list(_v131_validator().iter_errors(_minimal_v131_manifest()))
    assert not errors, f"Expected minimal manifest to be valid, got: {[e.message for e in errors]}"


def test_v131_full_manifest_valid():
    manifest = _minimal_v131_manifest()
    manifest.update(
        {
            "version": "1.2.3-rc.1+20261212",
            "localizationInfo": {
                "defaultLanguageTag": "en-us",
                "defaultLanguageFile": "en-us.json",
                "additionalLanguages": [
                    {"languageTag": "fr-fr", "file": "fr-fr.json"},
                    {"languageTag": "ja-jp", "file": "ja-jp.json"},
                ],
            },
            "staticTabs": [_make_static_tab("home")],
            "bots": [_make_bot()],
            "defaultGroupCapability": {
                "team": "tab",
                "groupchat": "bot",
                "meetings": "tab",
            },
            "agentConnectors": [
                _make_agent_connector({"type": "None"}),
                _make_agent_connector({"type": "OAuthPluginVault", "referenceId": "oauth-ref-1"}),
            ],
            "validDomains": ["contoso.example.com", "*.contoso.example.com"],
        }
    )
    manifest["developer"]["mpnId"] = "1234567890"
    manifest["name"]["full"] = "Contoso Enterprise Collaboration App"
    manifest["description"]["features"] = [
        {"title": "Fast Sync", "description": "Syncs items across channels."}
    ]
    manifest["icons"]["color32x32"] = "color32.png"

    errors = list(_v131_validator().iter_errors(manifest))
    assert not errors, f"Expected full manifest to be valid, got: {[e.message for e in errors]}"


# ---------------------------------------------------------------------------
# 3. Negative payload tests against teams/v1.31/MicrosoftTeams.schema.json
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_key",
    ["manifestVersion", "version", "id", "developer", "name", "description", "icons", "accentColor"],
)
def test_v131_rejects_missing_required_top_level_field(missing_key):
    manifest = _del_nested(_minimal_v131_manifest(), (missing_key,))
    errors = list(_v131_validator().iter_errors(manifest))
    assert errors, f"Expected validation error when '{missing_key}' is missing"


@pytest.mark.parametrize(
    "missing_path",
    [
        ("developer", "name"),
        ("developer", "websiteUrl"),
        ("developer", "privacyUrl"),
        ("developer", "termsOfUseUrl"),
        ("name", "short"),
        ("description", "short"),
        ("description", "full"),
        ("icons", "outline"),
        ("icons", "color"),
        ("localizationInfo", "defaultLanguageTag"),
        ("staticTabs", 0, "entityId"),
        ("staticTabs", 0, "scopes"),
        ("bots", 0, "botId"),
        ("bots", 0, "scopes"),
        ("description", "features", 0, "title"),
        ("description", "features", 0, "description"),
    ],
    ids=lambda p: ".".join(str(x) for x in p),
)
def test_v131_rejects_missing_nested_required_field(missing_path):
    manifest = _minimal_v131_manifest()
    manifest["localizationInfo"] = {"defaultLanguageTag": "en-us"}
    manifest["staticTabs"] = [_make_static_tab()]
    manifest["bots"] = [_make_bot()]
    manifest["description"]["features"] = [{"title": "Feature", "description": "Details"}]

    mutated = _del_nested(manifest, missing_path)
    errors = list(_v131_validator().iter_errors(mutated))
    assert errors, f"Expected validation error when {missing_path} is missing"


@pytest.mark.parametrize(
    "path,bad_value",
    [
        (("manifestVersion",), "1.30"),
        (("id",), "not-a-guid"),
        (("id",), "12345678-1234-1234-1234-12345678901"),
        (("id",), "gggggggg-1234-1234-1234-1234567890ab"),
        (("accentColor",), "4464EE"),
        (("accentColor",), "#FFF"),
        (("accentColor",), "#4464EG"),
        (("developer", "websiteUrl"), "contoso.example.com"),
        (("developer", "privacyUrl"), "ftp://contoso.example.com/privacy"),
        (("developer", "termsOfUseUrl"), "javascript:alert(1)"),
        (("localizationInfo", "defaultLanguageTag"), "en_US"),
        (("localizationInfo", "defaultLanguageTag"), "englishlanguage"),
        (("staticTabs", 0, "scopes", 0), "invalidScope"),
        (("bots", 0, "scopes", 0), "unknownSurface"),
        (("defaultGroupCapability", "team"), "extension"),
    ],
    ids=lambda val: str(val),
)
def test_v131_rejects_invalid_formats_and_enums(path, bad_value):
    manifest = _minimal_v131_manifest()
    manifest["localizationInfo"] = {"defaultLanguageTag": "en-us"}
    manifest["staticTabs"] = [_make_static_tab()]
    manifest["bots"] = [_make_bot()]
    manifest["defaultGroupCapability"] = {"team": "tab"}

    mutated = _set_nested(manifest, path, bad_value)
    errors = list(_v131_validator().iter_errors(mutated))
    assert errors, f"Expected validation error for {path}={bad_value!r}"


@pytest.mark.parametrize(
    "auth_type",
    [
        "OAuthPluginVault",
        "ApiKeyPluginVault",
        "DynamicClientRegistration",
        "AzureKeyVault",
        "ConnectionVault",
    ],
)
def test_v131_rejects_mcp_auth_without_reference_id(auth_type):
    """Verify Draft-07 if/then rule on remoteMcpServer.authorization enforces referenceId."""
    manifest = _minimal_v131_manifest()
    manifest["agentConnectors"] = [_make_agent_connector({"type": auth_type})]
    errors = list(_v131_validator().iter_errors(manifest))
    assert errors, f"Expected validation error when auth type '{auth_type}' omits referenceId"


@pytest.mark.parametrize(
    "path,bad_value",
    [
        (("version",), "1." + "0" * 255),
        (("developer", "name"), "A" * 33),
        (("developer", "mpnId"), "1" * 11),
        (("name", "short"), "N" * 31),
        (("name", "full"), "N" * 101),
        (("description", "short"), "D" * 81),
        (("description", "full"), "D" * 4001),
        (("description", "features"), []),
        (
            ("description", "features"),
            [{"title": f"F{i}", "description": "desc"} for i in range(4)],
        ),
        (("description", "features", 0, "title"), "T" * 46),
        (("description", "features", 0, "description"), "D" * 121),
        (("bots",), [_make_bot(), _make_bot()]),
        (("staticTabs",), [_make_static_tab(f"t{i}") for i in range(17)]),
        (("staticTabs",), [_make_static_tab("dup"), _make_static_tab("dup")]),
        (
            ("localizationInfo", "additionalLanguages"),
            [
                {"languageTag": "fr-fr", "file": "fr.json"},
                {"languageTag": "fr-fr", "file": "fr.json"},
            ],
        ),
    ],
    ids=[
        "version>256",
        "developer.name>32",
        "developer.mpnId>10",
        "name.short>30",
        "name.full>100",
        "description.short>80",
        "description.full>4000",
        "features_empty",
        "features>3",
        "feature.title>45",
        "feature.description>120",
        "bots>1",
        "staticTabs>16",
        "staticTabs_duplicate",
        "additionalLanguages_duplicate",
    ],
)
def test_v131_rejects_length_and_cardinality_violations(path, bad_value):
    manifest = _minimal_v131_manifest()
    manifest["localizationInfo"] = {"defaultLanguageTag": "en-us"}
    manifest["description"]["features"] = [{"title": "F1", "description": "desc"}]

    mutated = _set_nested(manifest, path, bad_value)
    errors = list(_v131_validator().iter_errors(mutated))
    assert errors, f"Expected validation error for {path}"


@pytest.mark.parametrize(
    "parent_path,extra_key",
    [
        ((), "unexpectedRootProp"),
        (("developer",), "unknownDevField"),
        (("name",), "medium"),
        (("description",), "tagline"),
        (("icons",), "monochrome"),
        (("localizationInfo",), "fallbackLanguage"),
        (("staticTabs", 0), "extraTabField"),
        (("bots", 0), "extraBotField"),
        (("defaultGroupCapability",), "groupChat"),  # Regression check for #188 (schema uses 'groupchat')
    ],
    ids=lambda val: str(val),
)
def test_v131_rejects_additional_properties(parent_path, extra_key):
    manifest = _minimal_v131_manifest()
    manifest["localizationInfo"] = {"defaultLanguageTag": "en-us"}
    manifest["staticTabs"] = [_make_static_tab()]
    manifest["bots"] = [_make_bot()]
    manifest["defaultGroupCapability"] = {"team": "tab"}

    mutated = _set_nested(manifest, parent_path + (extra_key,), "unexpected")
    errors = list(_v131_validator().iter_errors(mutated))
    assert errors, f"Expected additionalProperties error for {parent_path + (extra_key,)}"


# ---------------------------------------------------------------------------
# 4. Self-tests for validator helper edge cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pattern",
    [
        r"^[\p{L}][\p{L}0-9._]*$",
        r"\\p{L}{2}",
        r"[\p{L}-9]",
        r"[0-\p{L}]",
        r"\\a",
        r"^(?!.*[\r\n\f\b\v\u0007\t])[\S]*\.xll$",
    ],
)
def test_unicode_regex_checker_accepts_valid_and_escaped_patterns(pattern):
    checker = _make_unicode_aware_format_checker(Draft7Validator.FORMAT_CHECKER)
    checker.check(pattern, "regex")


@pytest.mark.parametrize(
    "bad_pattern",
    [
        r"\a",
        r"[\a]",
        r"[unclosed",
        r"(?invalid)",
        r"\p{}",
    ],
)
def test_unicode_regex_checker_rejects_invalid_patterns(bad_pattern):
    checker = _make_unicode_aware_format_checker(Draft7Validator.FORMAT_CHECKER)
    with pytest.raises(exceptions.FormatError):
        checker.check(bad_pattern, "regex")


def test_resolve_json_pointer_handles_valid_and_missing_targets():
    doc = {"definitions": {"a/b~c": {"type": "string"}}, "items": [{"x": 1}]}
    assert _resolve_json_pointer(doc, "#")
    assert _resolve_json_pointer(doc, "#/definitions/a~1b~0c")
    assert _resolve_json_pointer(doc, "#/items/0/x")
    assert not _resolve_json_pointer(doc, "#/definitions/missing")
    assert not _resolve_json_pointer(doc, "#/items/99")
    assert not _resolve_json_pointer(doc, "external.json#/foo")


def test_resolve_ref_handles_relative_files_and_rejects_broken_targets(tmp_path):
    target = tmp_path / "shared.schema.json"
    target.write_text(json.dumps({"definitions": {"Item": {"type": "string"}}}), encoding="utf-8")
    teams_sub = tmp_path / "teams" / "vNext"
    teams_sub.mkdir(parents=True)
    pub_target = teams_sub / "common.schema.json"
    pub_target.write_text(json.dumps({"definitions": {"Tag": {"type": "string"}}}), encoding="utf-8")

    root_doc = {"type": "object"}
    assert _resolve_ref(root_doc, str(tmp_path), "shared.schema.json", repo_root=str(tmp_path))
    assert _resolve_ref(
        root_doc, str(tmp_path), "shared.schema.json#/definitions/Item", repo_root=str(tmp_path)
    )
    assert _resolve_ref(
        root_doc,
        str(tmp_path),
        f"{PUBLISHED_PREFIX}teams/vNext/common.schema.json#/definitions/Tag",
        repo_root=str(tmp_path),
    )
    assert not _resolve_ref(
        root_doc, str(tmp_path), "shared.schema.json#/definitions/Missing", repo_root=str(tmp_path)
    )
    assert not _resolve_ref(
        root_doc, str(tmp_path), "missing.schema.json", repo_root=str(tmp_path)
    )
    assert not _resolve_ref(
        root_doc,
        str(tmp_path),
        f"{PUBLISHED_PREFIX}teams/vNext/missing.schema.json",
        repo_root=str(tmp_path),
    )
    assert not _resolve_ref(
        root_doc,
        str(tmp_path),
        f"{PUBLISHED_PREFIX}../outside.json",
        repo_root=str(tmp_path),
    )
    assert not _resolve_ref(
        root_doc, str(tmp_path), "https://example.com/external.schema.json", repo_root=str(tmp_path)
    )


def test_is_teams_schema_file_distinguishes_schemas_and_data(tmp_path):
    named_schema = tmp_path / "custom.schema.json"
    named_schema.write_text("{}", encoding="utf-8")
    dialect_schema = tmp_path / "schema.json"
    dialect_schema.write_text(
        json.dumps({"$schema": "http://json-schema.org/draft-07/schema#"}), encoding="utf-8"
    )
    sample_data = tmp_path / "sample-manifest.json"
    sample_data.write_text(
        json.dumps({"$schema": f"{PUBLISHED_PREFIX}teams/v1.31/MicrosoftTeams.schema.json"}),
        encoding="utf-8",
    )
    assert _is_teams_schema_file(str(named_schema))
    assert _is_teams_schema_file(str(dialect_schema))
    assert not _is_teams_schema_file(str(sample_data))
