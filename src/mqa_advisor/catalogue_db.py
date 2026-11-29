"""SQLite database holding the properties of every fetched catalogue record.

The database is derived data: the fetched files stay the source of truth and it can always be
rebuilt from them. It is not committed (`fetched_catalogues_data/*` is git-ignored).

A *resource* is a Dataset or a standalone Data Service of a catalogue; `property_value` holds
one row per property value of every *core entity* in the resource's record: a Dataset, a
Distribution or a Data Service (`entity_kind`). The other nodes of the JSON-LD graph (a
`dct:PeriodOfTime`, a legal resource, a contact point...) are *auxiliary nodes*: they have no
rows of their own. What an auxiliary node says is stored in the `value` of the property that
reaches it, as one JSON-LD expanded-form object (`value_kind = 'node'`), so reading a property
never needs a node id. Deleting a resource deletes its property rows (`ON DELETE CASCADE`), so
any table added later must reference `resource` the same way.

`proposed_property_value` holds the themes and keywords an LLM proposes for a resource (ADR-0017).
It references `resource` with `ON DELETE CASCADE`, so a reload deletes the proposals of every
resource it replaces, and a resource whose file is gone loses its proposals: the database always
mirrors the folder. `replace_proposals()` stores the proposals of one resource (replacing its
previous ones) and `read_proposals()` returns them. Each row also carries what its *proposal* (the
theme or keyword proposal of one resource, retries included) used: tokens, estimated cost, latency
and calls. These figures are repeated on every row of the proposal, so to total them count each
`(resource_pk, property_uri)` once; do not SUM over all rows.

`connect()` returns an open connection: the caller commits its writes and closes it. It also
creates three read-only views for the common questions: `catalogue_resources` (the Datasets
and standalone Data Services), `dataset_distributions` (`resource_pk, distribution_id`) and
`dataset_embedded_services` (`resource_pk, distribution_id, service_id`).

`load_catalogue()` fills the database from the files already fetched under
`{data_dir}/{env}/{catalogue}/`. It replaces each resource it loads (delete + insert), so
refreshing one record never reloads the others, and a full load also deletes resources whose
file is gone. The whole call is one transaction: any error leaves the previous data as it was.
Both `dataset_*.jsonld` files and standalone `dataservice_*.json` files are read; the latter
are mapped by `dataservice_mapping`. `connect()` raises `RuntimeError` on a database created
with the older layout (no `entity_kind` column): delete the file and load again. A proposal table
that only lacks usage columns is altered in place instead: its rows stay, with NULL figures.

Usage:

    conn = connect()
    try:
        load_catalogue("PROD", "nsip-lu", conn=conn)  # commits; or rolls back and raises
    finally:
        conn.close()
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import astuple, dataclass
from datetime import UTC, datetime
from pathlib import Path

from mqa_advisor import dataservice_mapping as dsm
from mqa_advisor.filenames import safe_file_component
from mqa_advisor.ingest import FETCHED_DATA_DIR

logger = logging.getLogger(__name__)

DB_PATH = FETCHED_DATA_DIR / "mqa.sqlite"

RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
_XSD = "http://www.w3.org/2001/XMLSchema#"
_DATASET_PREFIX = "dataset_"
_DATASET_SUFFIX = ".jsonld"
_DATASERVICE_PREFIX = "dataservice_"
_DATASERVICE_SUFFIX = ".json"
_ABSOLUTE_URI_PREFIXES = ("http://", "https://", "urn:")
_DCAT = "http://www.w3.org/ns/dcat#"
# The types whose nodes are core entities, and the `entity_kind` each one gives.
_CORE_KINDS = {
    _DCAT + "Dataset": "dataset",
    _DCAT + "Distribution": "distribution",
    _DCAT + "DataService": "dataservice",
}  # A node reached through one of these properties is a core entity of the given kind even when
# its own `@type` does not say so: (kind of the owner, property) -> kind of the target.
_CORE_REFERENCES = {
    ("dataset", _DCAT + "distribution"): "distribution",
    ("distribution", _DCAT + "accessService"): "dataservice",
}

# The usage of one proposal, as `(column, SQL type)`, all nullable (NULL: stored without figures).
# The table definition, the migration in `connect()` and the proposal column list come from this.
_USAGE_COLUMNS = (
    ("input_tokens", "INTEGER"),
    ("cached_tokens", "INTEGER"),
    ("output_tokens", "INTEGER"),
    ("cost_usd", "REAL"),  # an estimate
    ("latency_s", "REAL"),
    ("calls", "INTEGER"),
)
_USAGE_DDL = ",\n    ".join(f"{name} {sql_type}" for name, sql_type in _USAGE_COLUMNS)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS resource (
    resource_pk    INTEGER PRIMARY KEY,
    environment    TEXT NOT NULL,
    catalogue      TEXT NOT NULL,
    resource_type  TEXT NOT NULL CHECK (resource_type IN ('dataset', 'dataservice')),
    resource_id    TEXT NOT NULL,
    source_file    TEXT NOT NULL,
    loaded_at      TIMESTAMP NOT NULL,
    UNIQUE (environment, catalogue, resource_type, resource_id)
);

CREATE TABLE IF NOT EXISTS property_value (
    resource_pk    INTEGER NOT NULL REFERENCES resource(resource_pk) ON DELETE CASCADE,
    entity_id      TEXT NOT NULL,
    entity_kind    TEXT NOT NULL CHECK (entity_kind IN ('dataset', 'distribution', 'dataservice')),
    property_uri   TEXT NOT NULL,
    value          TEXT NOT NULL,
    value_kind     TEXT NOT NULL CHECK (value_kind IN ('literal', 'uri', 'bnode', 'node')),
    datatype       TEXT,
    lang           TEXT
);

CREATE INDEX IF NOT EXISTS property_value_entity   ON property_value (resource_pk, entity_id);
CREATE INDEX IF NOT EXISTS property_value_property ON property_value (resource_pk, property_uri);
CREATE INDEX IF NOT EXISTS property_value_kind     ON property_value (resource_pk, entity_kind);

-- Themes and keywords proposed by the LLM. Themes are `uri` rows (authority URI), keywords are
-- `literal` rows with a `lang`. `entity_kind` is keyed like `property_value` so embedded Data
-- Services can be added later without a schema change.
CREATE TABLE IF NOT EXISTS proposed_property_value (
    resource_pk     INTEGER NOT NULL REFERENCES resource(resource_pk) ON DELETE CASCADE,
    entity_id       TEXT NOT NULL,
    entity_kind     TEXT NOT NULL CHECK (entity_kind IN ('dataset', 'dataservice')),
    property_uri    TEXT NOT NULL,
    value           TEXT NOT NULL,
    value_kind      TEXT NOT NULL CHECK (value_kind IN ('literal', 'uri')),
    lang            TEXT,
    prompt_name     TEXT NOT NULL,
    prompt_version  INTEGER NOT NULL,
    prompt_sha256   TEXT NOT NULL,
    model           TEXT NOT NULL,
    proposed_at     TIMESTAMP NOT NULL,
    {_USAGE_DDL}
);
CREATE INDEX IF NOT EXISTS proposed_property_value_resource
    ON proposed_property_value (resource_pk, property_uri);

-- Plain views (saved queries, no stored data): they always reflect the current rows.
-- All Datasets and standalone Data Services; embedded Data Services are not resources.
CREATE VIEW IF NOT EXISTS catalogue_resources AS
SELECT environment, catalogue, resource_type, resource_id, resource_pk
FROM resource;

-- The Distributions of each Dataset: the references in its `dcat:distribution` properties
-- (literal values are not node ids).
CREATE VIEW IF NOT EXISTS dataset_distributions AS
SELECT pv.resource_pk AS resource_pk, pv.value AS distribution_id
FROM property_value AS pv
JOIN resource AS r ON r.resource_pk = pv.resource_pk
WHERE r.resource_type = 'dataset'
  AND pv.entity_kind = 'dataset'
  AND pv.property_uri = 'http://www.w3.org/ns/dcat#distribution'
  AND pv.value_kind IN ('uri', 'bnode');

-- The Data Services embedded in a Dataset, through each Distribution's `dcat:accessService`.
-- The join is on (resource_pk, entity_id), so a service shared by two Datasets is returned
-- once for each of them.
CREATE VIEW IF NOT EXISTS dataset_embedded_services AS
SELECT dd.resource_pk AS resource_pk,
       dd.distribution_id AS distribution_id,
       pv.value AS service_id
FROM dataset_distributions AS dd
JOIN property_value AS pv
  ON pv.resource_pk = dd.resource_pk AND pv.entity_id = dd.distribution_id
WHERE pv.entity_kind = 'distribution'
  AND pv.property_uri = 'http://www.w3.org/ns/dcat#accessService'
  AND pv.value_kind IN ('uri', 'bnode');
"""


# SQLite has no timestamp type: `loaded_at` is stored as ISO 8601 text and converted to and
# from a `datetime` here, because the adapters/converters built into `sqlite3` are deprecated.
def _adapt_datetime(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("loaded_at must be timezone-aware (UTC); got a naive datetime")
    return value.isoformat()


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter(
    "TIMESTAMP", lambda raw: datetime.fromisoformat(raw.decode())
)


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database at `path`, creating the file, tables and indexes if missing.

    A proposal table made before the usage columns existed gets them added. Foreign keys are
    switched on for the returned connection (SQLite has them off by default, and the cascade
    depends on them). Calling this again on the same path changes nothing.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        columns = {r[1] for r in conn.execute("PRAGMA table_info(property_value)")}
        if columns and "entity_kind" not in columns:
            raise RuntimeError(
                f"{path} was created with an older layout (no entity_kind column): delete it"
                " and rebuild it with `python -m mqa_advisor.pipeline {catalogue} --steps db`"
            )
        conn.executescript(SCHEMA)
        _add_missing_usage_columns(conn, path)
    except BaseException:
        conn.close()
        raise
    return conn


def _add_missing_usage_columns(conn: sqlite3.Connection, path: Path) -> None:
    """Update an older proposal table (`CREATE TABLE IF NOT EXISTS` leaves it as it is)."""
    existing = {
        r[1] for r in conn.execute("PRAGMA table_info(proposed_property_value)")
    }
    missing = [column for column in _USAGE_COLUMNS if column[0] not in existing]
    for name, sql_type in missing:
        # Both come from the module constant: DDL cannot take parameters.
        conn.execute(
            f"ALTER TABLE proposed_property_value ADD COLUMN {name} {sql_type}"
        )
    if missing:
        logger.info(
            "%s: added the column(s) %s to proposed_property_value",
            path,
            ", ".join(name for name, _ in missing),
        )


@dataclass(frozen=True)
class LoadSummary:
    """What a `load_catalogue` call did.

    `orphan_nodes` counts the auxiliary nodes that no core entity reaches, so they are not
    stored; the load logs one warning with this count, and each node at DEBUG level.
    `proposals_removed` counts the proposals deleted with the resources the load replaced or pruned.
    """

    resources: int
    pruned: int
    rows: int
    orphan_nodes: int
    proposals_removed: int = 0


@dataclass(frozen=True)
class ProposedValue:
    """One proposed theme or keyword, as stored in `proposed_property_value`.

    A theme is a `uri` value (the authority URI) without `lang`; a keyword is a `literal`
    value with a `lang`. `proposed_at` must be timezone-aware (UTC). The last six fields are
    the usage of the whole proposal this value belongs to (the same on each of its values);
    `None` means it was stored without that figure.
    """

    entity_id: str
    entity_kind: str
    property_uri: str
    value: str
    value_kind: str
    lang: str | None
    prompt_name: str
    prompt_version: int
    prompt_sha256: str
    model: str
    proposed_at: datetime
    input_tokens: int | None = None  # uncached input
    cached_tokens: int | None = None  # input read from the prompt cache
    output_tokens: int | None = None
    cost_usd: float | None = None  # an estimate
    latency_s: float | None = None
    calls: int | None = None


# In the order of the `ProposedValue` fields: rows are written with `astuple` and read by position.
_PROPOSAL_COLUMN_NAMES = (
    "entity_id",
    "entity_kind",
    "property_uri",
    "value",
    "value_kind",
    "lang",
    "prompt_name",
    "prompt_version",
    "prompt_sha256",
    "model",
    "proposed_at",
    *(name for name, _ in _USAGE_COLUMNS),
)
_PROPOSAL_COLUMNS = ", ".join(_PROPOSAL_COLUMN_NAMES)
# One placeholder per proposal column, plus one for `resource_pk`.
_PROPOSAL_PLACEHOLDERS = ", ".join("?" * (len(_PROPOSAL_COLUMN_NAMES) + 1))


_REQUIRED_TEXT_FIELDS = ("value", "prompt_name", "model", "prompt_sha256")


def _check_proposals(proposals: list[ProposedValue]) -> None:
    """Raise `ValueError` naming the first proposal that must not be stored.

    A proposal is rejected when its value or provenance (`prompt_name`, `model`,
    `prompt_sha256`) is empty, when a `uri` value has a `lang`, when a `literal` value has
    none (themes are `uri` rows without a language, keywords are `literal` rows with one), or
    when a usage figure is negative. The whole list is checked before anything is written. (No CHECK constraint for the pairing: it
    could not name the row, and it would not reach databases created earlier.)
    """
    for position, proposal in enumerate(proposals):
        problem = None
        for field in _REQUIRED_TEXT_FIELDS:
            if not getattr(proposal, field):
                problem = f"{field} must not be empty"
                break
        else:
            if proposal.value_kind == "uri" and proposal.lang is not None:
                problem = "a uri value must not have a lang"
            elif proposal.value_kind == "literal" and not proposal.lang:
                problem = "a literal value must have a lang"
            else:
                for name, _ in _USAGE_COLUMNS:
                    figure = getattr(proposal, name)
                    if figure is not None and figure < 0:
                        problem = f"{name} must not be negative"
                        break
        if problem:
            raise ValueError(f"proposal {position} ({proposal}): {problem}")


def replace_proposals(
    conn: sqlite3.Connection, resource_pk: int, proposals: list[ProposedValue]
) -> None:
    """Replace the proposals of one resource with `proposals`, in one transaction.

    Deletes the resource's previous proposals and inserts the new ones (an empty list just
    clears them). Commits on success; on any error rolls back, so the previous proposals stay.
    `conn` must have no pending writes (the commit or rollback here would take the caller's own
    uncommitted work with it): otherwise `RuntimeError` is raised and nothing is done. An empty
    value or provenance field, a `uri` proposal with a `lang`, a `literal` one without, or a
    negative usage figure raises `ValueError` before anything is written. Apart from that and the table's CHECK constraints,
    the values are stored as given.
    """
    if conn.in_transaction:
        raise RuntimeError(
            "replace_proposals needs a connection with no pending writes; commit or roll back first"
        )
    _check_proposals(proposals)
    try:
        conn.execute(
            "DELETE FROM proposed_property_value WHERE resource_pk = ?", (resource_pk,)
        )
        conn.executemany(
            f"INSERT INTO proposed_property_value (resource_pk, {_PROPOSAL_COLUMNS})"
            f" VALUES ({_PROPOSAL_PLACEHOLDERS})",
            [(resource_pk, *astuple(p)) for p in proposals],
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def read_proposals(conn: sqlite3.Connection, resource_pk: int) -> list[ProposedValue]:
    """Return the proposals of one resource, ordered by property and then insertion order."""
    rows = conn.execute(
        f"SELECT {_PROPOSAL_COLUMNS} FROM proposed_property_value WHERE resource_pk = ?"
        " ORDER BY property_uri, rowid",
        (resource_pk,),
    )
    return [ProposedValue(*row) for row in rows]


# One `property_value` row without its `resource_pk`:
# (entity_id, entity_kind, property_uri, value, value_kind, datatype, lang)
_Row = tuple[str, str, str, str, str, str | None, str | None]


def _expand(term: str, context: dict[str, str], source: str) -> str:
    """Expand `prefix:local` to a full URI through the file's `@context`.

    Absolute URIs are returned as they are. Anything else (an undefined prefix, a bare word)
    means the file is malformed, so it raises instead of silently dropping the term.
    """
    prefix, sep, rest = term.partition(":")
    if sep and prefix in context:
        return context[prefix] + rest
    if term.startswith(_ABSOLUTE_URI_PREFIXES):
        return term
    raise ValueError(
        f"{source}: cannot expand {term!r}, prefix not defined in its @context"
    )


def _native_literal(value: bool | float) -> tuple[str, str]:
    """Value text and `xsd` datatype of a native JSON boolean or number."""
    if isinstance(value, bool):  # before int: bool is a subclass of int
        return ("true" if value else "false"), _XSD + "boolean"
    if isinstance(value, int):
        return str(value), _XSD + "integer"
    return str(value), _XSD + "double"


def _require_str(value: object, what: str, source: str) -> None:
    """Raise a `ValueError` naming the file when a JSON-LD id or type is not a string."""
    if not isinstance(value, str):
        raise ValueError(f"{source}: {what} must be a string, got {value!r}")  # noqa: TRY004 - malformed file, one exception type


def _value_columns(
    item: object, context: dict[str, str], source: str
) -> tuple[str, str, str | None, str | None]:
    """(value, value_kind, datatype, lang) for one value of a property."""
    if isinstance(item, str):
        return item, "literal", None, None
    if isinstance(item, bool | int | float):
        value, datatype = _native_literal(item)
        return value, "literal", datatype, None
    if isinstance(item, dict) and "@id" in item:
        # A reference only: properties of the target are separate nodes in `@graph`. An object
        # with more keys would lose them silently, so it is rejected like any malformed file.
        extra = set(item) - {"@id"}
        if extra:
            raise ValueError(
                f"{source}: embedded node {item['@id']!r} has properties {sorted(extra)}"
                " besides @id; expected a flat @graph"
            )
        _require_str(item["@id"], "@id", source)
        kind = "bnode" if item["@id"].startswith("_:") else "uri"
        return item["@id"], kind, None, None
    if isinstance(item, dict) and "@value" in item:
        raw = item["@value"]
        if isinstance(raw, bool | int | float):
            value, datatype = _native_literal(raw)
        else:
            value, datatype = str(raw), None
        if "@type" in item:
            _require_str(item["@type"], "@type", source)
            datatype = _expand(item["@type"], context, source)
        return value, "literal", datatype, item.get("@language")
    raise ValueError(f"{source}: unsupported value {item!r}")


def _node_id(node: object, source: str) -> str:
    """The `@id` of a `@graph` node, which must be an object with a string `@id`."""
    if not isinstance(node, dict) or "@id" not in node:
        raise ValueError(f"{source}: node without @id: {node!r}")
    _require_str(node["@id"], "@id", source)
    return node["@id"]


def _node_types(node: dict, context: dict[str, str], source: str) -> list[str]:
    """The `@type` values of a node, as full URIs."""
    types = node.get("@type", [])
    types = [types] if isinstance(types, str) else types
    if not isinstance(types, list):
        raise ValueError(  # noqa: TRY004 - malformed file, one exception type
            f"{source}: @type of {node['@id']} must be a string or a list"
        )
    for t in types:
        _require_str(t, "@type", source)
    return [_expand(t, context, source) for t in types]


def _node_properties(node: dict, context: dict[str, str], source: str):
    """(property URI, list of raw values) for each property of a node."""
    for key, raw in node.items():
        if key in ("@id", "@type"):
            continue
        if key.startswith("@"):
            raise ValueError(
                f"{source}: unsupported keyword {key!r} in node {node['@id']}"
            )
        yield _expand(key, context, source), raw if isinstance(raw, list) else [raw]


def _literal_json(value: str, datatype: str | None, lang: str | None) -> dict:
    """A literal as a JSON-LD expanded-form value object."""
    out = {"@value": value}
    if datatype is not None:
        out["@type"] = datatype
    if lang is not None:
        out["@language"] = lang
    return out


def _node_json(
    node_id: str,
    graph: _Graph,
    context: dict[str, str],
    source: str,
    path: tuple[str, ...] = (),
) -> dict:
    """What an auxiliary node says, as a JSON-LD expanded-form object.

    `@id` is kept for a URI node and left out for a bnode (its id means nothing outside the
    file). A reference to a core entity, or to an id the graph does not describe, stays a
    bare `{"@id": uri}` (a bnode gives `{}`); a reference to another auxiliary node is that
    node's object, recursively. `graph.reached` collects the auxiliary nodes visited.
    """
    graph.reached.add(node_id)
    node = graph.nodes[node_id]
    path = (*path, node_id)
    out: dict = {}
    if not node_id.startswith("_:"):
        out["@id"] = node_id
    types = sorted(_node_types(node, context, source))
    if types:
        out["@type"] = types
    for property_uri, items in _node_properties(node, context, source):
        values = out.setdefault(property_uri, [])
        for item in items:
            value, kind, datatype, lang = _value_columns(item, context, source)
            if kind == "literal":
                values.append(_literal_json(value, datatype, lang))
            elif value in graph.nodes and value not in graph.core:
                if value in path:
                    raise ValueError(f"{source}: node {value} refers back to itself")
                values.append(_node_json(value, graph, context, source, path))
            else:
                values.append({"@id": value} if kind == "uri" else {})
    return out


@dataclass
class _Graph:
    """The nodes of one JSON-LD file by id, which of them are core entities, and which
    auxiliary nodes the rows built so far have reached."""

    nodes: dict[str, dict]
    core: dict[str, str]  # node id -> entity_kind
    reached: set[str]


def _core_kind(types: list[str], node_id: str, source: str) -> str | None:
    """The `entity_kind` of a node with these types, or None for an auxiliary node."""
    kinds = {_CORE_KINDS[t] for t in types if t in _CORE_KINDS}
    if len(kinds) > 1:
        raise ValueError(
            f"{source}: node {node_id} has several core types ({sorted(kinds)})"
        )
    return next(iter(kinds), None)


def _promote_referenced(graph: _Graph, context: dict[str, str], source: str) -> None:
    """Make core the nodes that a core entity reaches through `_CORE_REFERENCES`.

    Without it, a Distribution or Data Service whose `@type` is missing or not DCAT would be
    folded into its owner's `node` value and disappear from the views.
    """
    queue = list(graph.core)
    while queue:
        node_id = queue.pop()
        kind = graph.core[node_id]
        for property_uri, items in _node_properties(
            graph.nodes[node_id], context, source
        ):
            target_kind = _CORE_REFERENCES.get((kind, property_uri))
            if target_kind is None:
                continue
            for item in items:
                ref = item.get("@id") if isinstance(item, dict) else None
                if (
                    isinstance(ref, str)
                    and ref in graph.nodes
                    and ref not in graph.core
                ):
                    graph.core[ref] = target_kind
                    queue.append(ref)


def _core_rows(
    node_id: str, kind: str, graph: _Graph, context: dict[str, str], source: str
) -> list[_Row]:
    """The rows of one core entity: its types, then one row per property value."""
    node = graph.nodes[node_id]
    rows: list[_Row] = [
        (node_id, kind, RDF_TYPE, t, "uri", None, None)
        for t in _node_types(node, context, source)
    ]
    for property_uri, items in _node_properties(node, context, source):
        for item in items:
            value, value_kind, datatype, lang = _value_columns(item, context, source)
            if (
                value_kind != "literal"
                and value in graph.nodes
                and value not in graph.core
            ):
                value = json.dumps(
                    _node_json(value, graph, context, source),
                    sort_keys=True,
                    ensure_ascii=False,
                )
                value_kind = "node"
            rows.append(
                (node_id, kind, property_uri, value, value_kind, datatype, lang)
            )
    return rows


def _parse_dataset_file(path: Path) -> tuple[list[_Row], int]:
    """Rows of one Dataset file and the number of its auxiliary nodes that were not reached."""
    source = path.name
    resource_id = source.removeprefix(_DATASET_PREFIX).removesuffix(_DATASET_SUFFIX)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{source}: not valid JSON ({exc})") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("@graph"), list):
        raise ValueError(f"{source}: expected an object with a @graph list")  # noqa: TRY004 - malformed file, one exception type
    context = doc.get("@context")
    if not isinstance(context, dict):
        raise ValueError(f"{source}: @context must be a prefix -> URI mapping")  # noqa: TRY004 - same

    graph = _Graph(nodes={}, core={}, reached=set())
    for node in doc["@graph"]:
        node_id = _node_id(node, source)
        if node_id in graph.nodes:
            raise ValueError(f"{source}: node {node_id} appears twice in @graph")
        graph.nodes[node_id] = node
        kind = _core_kind(_node_types(node, context, source), node_id, source)
        if kind is not None:
            graph.core[node_id] = kind
    _promote_referenced(graph, context, source)
    if "dataset" not in graph.core.values():
        raise ValueError(f"{source}: no dcat:Dataset node in @graph")

    rows: list[_Row] = []
    for node_id, kind in graph.core.items():
        rows.extend(_core_rows(node_id, kind, graph, context, source))
    orphans = [n for n in graph.nodes if n not in graph.core and n not in graph.reached]
    for node_id in orphans:
        logger.debug(
            "resource %s: node %s is not reached from any Dataset, Distribution or"
            " Data Service, not stored",
            resource_id,
            node_id,
        )
    return rows, len(orphans)


def _object(value: object, what: str, source: str) -> dict:
    """`value` as a dict, or a `ValueError` naming the file."""
    if not isinstance(value, dict):
        raise ValueError(f"{source}: {what} must be an object, got {value!r}")  # noqa: TRY004 - malformed file, one exception type
    return value


def _list(value: object, what: str, source: str) -> list:
    """`value` as a list, or a `ValueError` naming the file."""
    if not isinstance(value, list):
        raise ValueError(f"{source}: {what} must be a list, got {value!r}")  # noqa: TRY004 - same
    return value


def _text(value: object, what: str, source: str) -> str:
    """`value` as a string, or a `ValueError` naming the file."""
    if not isinstance(value, str):
        raise ValueError(f"{source}: {what} must be a string, got {value!r}")  # noqa: TRY004 - same
    return value


def _without_nulls(obj: dict) -> dict:
    """`obj` without its null values: the API sends an explicit null for an absent field."""
    return {k: v for k, v in obj.items() if v is not None}


def _nested_rows(
    key: str, node: dsm.NestedNode, raw: object, root: str, source: str
) -> list[_Row]:
    """One `node` row of the root for each nested `publisher` / `contact_point` object."""
    items = _list(raw, key, source) if node.many else [raw]
    rows: list[_Row] = []
    for item in items:
        item = _object(item, key, source)
        json_type = _text(item.get("type"), f"{key}.type", source)
        if json_type not in node.types:
            raise ValueError(f"{source}: unsupported {key} type {json_type!r}")
        extra = set(item) - {"type"} - node.fields.keys()
        if extra:
            raise ValueError(f"{source}: unmapped key(s) {sorted(extra)} in {key}")
        item = _without_nulls(item)
        content: dict = {"@type": [node.types[json_type]]}
        for field, (prop, kind) in node.fields.items():
            if field in item:
                value = _text(item[field], f"{key}.{field}", source)
                content[prop] = [{"@id": value} if kind == "uri" else {"@value": value}]
        rows.append(
            (
                root,
                "dataservice",
                node.reference,
                json.dumps(content, sort_keys=True, ensure_ascii=False),
                "node",
                None,
                None,
            )
        )
    return rows


def _parse_dataservice_file(path: Path) -> tuple[str, list[_Row]]:
    """(resource_id, rows) of one standalone Data Service file.

    The record is the `result` object of the EDP API envelope. Its `id` is the resource id
    and every other key must be mapped or ignored in `dataservice_mapping`.
    """
    source = path.name
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{source}: not valid JSON ({exc})") from exc
    record = _object(_object(doc, "the file", source).get("result"), "result", source)
    unknown = record.keys() - dsm.MAPPED_KEYS - dsm.IGNORED_KEYS
    if unknown:
        raise ValueError(
            f"{source}: unmapped key(s) {sorted(unknown)}; map or ignore them"
        )
    record = _without_nulls(record)
    if dsm.ID_KEY not in record:
        raise ValueError(f"{source}: record without id")
    root = _text(record[dsm.ID_KEY], "id", source)
    root_type = dsm.DATA_SERVICE_TYPE

    rows: list[_Row] = [
        (root, "dataservice", dsm.RDF_TYPE, root_type, "uri", None, None)
    ]

    def add(prop: str, value: str, kind: str, lang: str | None = None) -> None:
        rows.append((root, "dataservice", prop, value, kind, None, lang))

    for key, prop in dsm.LANGUAGE_MAP_KEYS.items():
        for lang, text in _object(record.get(key, {}), key, source).items():
            add(prop, _text(text, f"{key}.{lang}", source), "literal", lang)
    for item in _list(record.get(dsm.KEYWORDS_KEY, []), dsm.KEYWORDS_KEY, source):
        item = _without_nulls(_object(item, dsm.KEYWORDS_KEY, source))
        label = _text(item.get("label"), "keyword label", source)
        language = item.get("language")
        if language is not None:
            language = _text(language, "keyword language", source)
        add(dsm.KEYWORDS_PROPERTY, label, "literal", language)
    for key, prop in dsm.URI_LIST_KEYS.items():
        for uri in _list(record.get(key, []), key, source):
            add(prop, _text(uri, key, source), "uri")
    for key, prop in dsm.RESOURCE_KEYS.items():
        if key in record:
            resource = _object(record[key], key, source).get("resource")
            add(prop, _text(resource, f"{key}.resource", source), "uri")
    for key, prop in dsm.RESOURCE_LIST_KEYS.items():
        for item in _list(record.get(key, []), key, source):
            resource = _object(item, key, source).get("resource")
            add(prop, _text(resource, f"{key}.resource", source), "uri")
    for key, node in dsm.NESTED_KEYS.items():
        if key in record:
            rows.extend(_nested_rows(key, node, record[key], root, source))
    return root, rows


def _check_resource_id(resource_id: str) -> None:
    """Reject an empty id or one with a path separator, which must not reach a path.

    Other characters unsafe in a file name are fine here: a Data Service `id` can contain `:`
    and is looked up through `safe_file_component`; a Dataset id with such a character cannot
    match a file, so it is simply not found.
    """
    if not resource_id or "/" in resource_id or "\\" in resource_id:
        raise ValueError(f"invalid resource id: {resource_id!r}")


def _dataset_files(directory: Path, resource_ids: list[str] | None) -> dict[str, Path]:
    """Dataset files to load by resource id: all of them, or those of the requested ids."""
    if resource_ids is None:
        paths = sorted(directory.glob(f"{_DATASET_PREFIX}*{_DATASET_SUFFIX}"))
        return {
            p.name.removeprefix(_DATASET_PREFIX).removesuffix(_DATASET_SUFFIX): p
            for p in paths
        }
    # A Dataset id is a file name, so one with unsafe characters cannot name a Dataset file.
    paths = {
        rid: directory / f"{_DATASET_PREFIX}{rid}{_DATASET_SUFFIX}"
        for rid in resource_ids
        if safe_file_component(rid) == rid
    }
    return {rid: p for rid, p in paths.items() if p.is_file()}


def _dataservice_files(
    directory: Path, resource_ids: list[str] | None
) -> dict[str, Path]:
    """Data Service files to load: all of them, or those of the requested ids.

    A Data Service file is named after its id with unsafe characters replaced, so a requested
    id selects `dataservice_{safe_file_component(id)}.json` if it exists. The result is keyed by
    requested id, or by file name when every file is wanted.
    """
    if resource_ids is None:
        paths = sorted(directory.glob(f"{_DATASERVICE_PREFIX}*{_DATASERVICE_SUFFIX}"))
        return {p.name: p for p in paths}
    paths = {
        rid: directory
        / f"{_DATASERVICE_PREFIX}{safe_file_component(rid)}{_DATASERVICE_SUFFIX}"
        for rid in resource_ids
    }
    return {rid: p for rid, p in paths.items() if p.is_file()}


def _replace_resource(
    conn: sqlite3.Connection,
    env: str,
    catalogue: str,
    resource_type: str,
    resource_id: str,
    source_file: str,
    rows: list[_Row],
    loaded_at: datetime,
) -> None:
    """Delete the resource's `resource` row (cascading to its values) and insert it again."""
    conn.execute(
        "DELETE FROM resource WHERE environment = ? AND catalogue = ?"
        " AND resource_type = ? AND resource_id = ?",
        (env, catalogue, resource_type, resource_id),
    )
    cur = conn.execute(
        "INSERT INTO resource (environment, catalogue, resource_type, resource_id, source_file,"
        " loaded_at) VALUES (?, ?, ?, ?, ?, ?)",
        (env, catalogue, resource_type, resource_id, source_file, loaded_at),
    )
    conn.executemany(
        "INSERT INTO property_value (resource_pk, entity_id, entity_kind, property_uri, value,"
        " value_kind, datatype, lang) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [(cur.lastrowid, *row) for row in rows],
    )


def _prune(
    conn: sqlite3.Connection,
    env: str,
    catalogue: str,
    resource_type: str,
    keep: set[str],
) -> int:
    """Delete the catalogue's resources of `resource_type` whose id is not in `keep`."""
    stored = conn.execute(
        "SELECT resource_id FROM resource WHERE environment = ? AND catalogue = ?"
        " AND resource_type = ?",
        (env, catalogue, resource_type),
    ).fetchall()
    gone = [
        (env, catalogue, resource_type, rid) for (rid,) in stored if rid not in keep
    ]
    conn.executemany(
        "DELETE FROM resource WHERE environment = ? AND catalogue = ?"
        " AND resource_type = ? AND resource_id = ?",
        gone,
    )
    return len(gone)


def _count_proposals(conn: sqlite3.Connection, env: str, catalogue: str) -> int:
    """How many proposals the catalogue's resources have.

    It counts the whole catalogue on purpose, also when only some resources are reloaded: the
    difference between the count before and after the load is exactly the rows removed.
    """
    return conn.execute(
        "SELECT COUNT(*) FROM proposed_property_value AS p"
        " JOIN resource AS r USING (resource_pk)"
        " WHERE r.environment = ? AND r.catalogue = ?",
        (env, catalogue),
    ).fetchone()[0]


def load_catalogue(
    env: str,
    catalogue: str,
    *,
    resource_ids: Iterable[str] | None = None,
    conn: sqlite3.Connection | None = None,
    data_dir: Path = FETCHED_DATA_DIR,
) -> LoadSummary:
    """Load the fetched Dataset and Data Service files of `catalogue` into the database.

    Reads `dataset_*.jsonld` and `dataservice_*.json` in `{data_dir}/{env}/{catalogue}/`: all
    of them, or only those selected by `resource_ids` (a Dataset's file name without
    `dataset_` and `.jsonld`, or a Data Service's `id`). Each loaded file replaces its
    resource's previous rows. A full load (`resource_ids=None`) also deletes the catalogue's
    resources whose file is gone; a load with `resource_ids` deletes nothing else. An id
    without a file, an invalid id, a missing directory on a full load, or a malformed file
    raises, and everything done so far is rolled back.

    `conn` must come from `connect()` (the cascade needs foreign keys on) and must have no
    pending writes: the load commits on success and rolls back on error, which would commit or
    discard the caller's own uncommitted work too. It is left open. When `conn` is `None`, the
    default database is opened and closed here.
    """
    directory = Path(data_dir) / env / catalogue
    own_conn = conn is None
    if conn is None:
        conn = connect()
    resources = rows_count = orphan_nodes = orphan_resources = 0
    try:
        ids = None if resource_ids is None else list(dict.fromkeys(resource_ids))
        for resource_id in ids or []:
            _check_resource_id(resource_id)
        if ids is None and not directory.is_dir():
            raise FileNotFoundError(f"catalogue directory not found: {directory}")
        dataset_files = _dataset_files(directory, ids)
        dataservice_files = _dataservice_files(directory, ids)
        for rid in ids or []:
            if rid not in dataset_files and rid not in dataservice_files:
                raise FileNotFoundError(
                    f"no Dataset or Data Service file for resource id {rid!r} in {directory}"
                )
        proposals_before = _count_proposals(conn, env, catalogue)
        loaded_at = datetime.now(UTC)
        # One file at a time, so memory does not grow with the catalogue; a malformed file
        # raises here and the rollback below undoes the files already written.
        for rid, path in dataset_files.items():
            rows, orphans = _parse_dataset_file(path)
            _replace_resource(
                conn, env, catalogue, "dataset", rid, path.name, rows, loaded_at
            )
            resources += 1
            rows_count += len(rows)
            orphan_nodes += orphans
            orphan_resources += bool(orphans)
        service_files: dict[str, str] = {}  # resource id -> file it came from
        # Two requested ids can map to the same file: load each file once.
        for path in dict.fromkeys(dataservice_files.values()):
            rid, rows = _parse_dataservice_file(path)
            if rid in service_files:
                raise ValueError(
                    f"{path.name}: Data Service id {rid!r} is also in {service_files[rid]}"
                )
            service_files[rid] = path.name
            _replace_resource(
                conn, env, catalogue, "dataservice", rid, path.name, rows, loaded_at
            )
            resources += 1
            rows_count += len(rows)
        pruned = 0
        if ids is None:
            pruned = _prune(conn, env, catalogue, "dataset", set(dataset_files))
            pruned += _prune(conn, env, catalogue, "dataservice", set(service_files))
        # The cascade removed the proposals of every replaced or pruned resource: the difference
        # is how many (the load never adds proposals).
        proposals_removed = proposals_before - _count_proposals(conn, env, catalogue)
        if proposals_removed < 0:  # the load never adds proposals: this would be a bug
            raise RuntimeError(
                f"{env}/{catalogue}: negative proposals_removed ({proposals_removed})"
            )
        conn.commit()
        # Always logged so every reload is tracked; a warning when real data was lost.
        logger.log(
            logging.WARNING if proposals_removed else logging.INFO,
            "%s/%s: removed %d proposal(s) with the reloaded resources",
            env,
            catalogue,
            proposals_removed,
        )
        if orphan_nodes:
            logger.warning(
                "%s/%s: %d node(s) in %d resource(s) are not reached from any Dataset,"
                " Distribution or Data Service and were not stored. Set the %s logger to"
                " DEBUG to list them.",
                env,
                catalogue,
                orphan_nodes,
                orphan_resources,
                __name__,
            )
    except BaseException:
        conn.rollback()
        raise
    finally:
        if own_conn:
            conn.close()
    return LoadSummary(
        resources=resources,
        pruned=pruned,
        rows=rows_count,
        orphan_nodes=orphan_nodes,
        proposals_removed=proposals_removed,
    )
