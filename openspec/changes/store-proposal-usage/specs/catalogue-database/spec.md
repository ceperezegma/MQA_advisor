## ADDED Requirements

### Requirement: Connection adds missing usage columns to an existing proposal table
`connect(path)` SHALL add to an existing `proposed_property_value` table every usage column it lacks (`input_tokens`, `cached_tokens`, `output_tokens`, `cost_usd`, `latency_s`, `calls`), as a nullable column of its type. It SHALL keep every existing row unchanged, with null in the added columns, and SHALL NOT change the other tables. Calling it again SHALL change nothing.

#### Scenario: Old table with a row
- **WHEN** `connect()` is called on a database whose proposal table has none of the usage columns and holds a row
- **THEN** the six columns exist, the row keeps its earlier values and its six figures are null

#### Scenario: Second connect after the columns were added
- **WHEN** `connect()` is called again on that database
- **THEN** no error is raised and the schema and rows are unchanged

#### Scenario: Partly altered table
- **WHEN** the table has only some of the usage columns
- **THEN** `connect()` adds the missing ones

## MODIFIED Requirements

### Requirement: Connection creates the proposal table
`connect(path)` SHALL also create, when they do not exist, the table `proposed_property_value` and the index `proposed_property_value_resource (resource_pk, property_uri)`. The table SHALL have the columns `resource_pk` (not null, referencing `resource(resource_pk)` with `ON DELETE CASCADE`), `entity_id`, `entity_kind` (only `dataset` or `dataservice`), `property_uri`, `value`, `value_kind` (only `literal` or `uri`), `lang` (nullable), `prompt_name`, `prompt_version` (integer), `prompt_sha256`, `model`, `proposed_at` (a UTC timestamp), `input_tokens` (integer), `cached_tokens` (integer), `output_tokens` (integer), `cost_usd` (real, an estimate in USD), `latency_s` (real, seconds) and `calls` (integer); every column except `lang` and the six usage columns (`input_tokens` to `calls`) SHALL be not null. A null usage figure means the row was written without one (for example before these columns existed). Creating it SHALL NOT change the existing tables, views or indexes, and SHALL NOT change what `connect()` does with a database created with the older layout.

#### Scenario: Fresh path
- **WHEN** `connect()` is called on a path where no file exists
- **THEN** the file has `proposed_property_value` and the index `proposed_property_value_resource` in addition to the existing tables

#### Scenario: Database that already has the other tables
- **WHEN** `connect()` is called on a database that holds `resource` and `property_value` rows but no `proposed_property_value` table
- **THEN** the proposal table is created and the existing rows are unchanged

#### Scenario: Repeated call
- **WHEN** `connect()` is called again on the same path after proposals were stored
- **THEN** no error is raised and the proposals are unchanged

#### Scenario: Invalid entity_kind
- **WHEN** a proposal row is inserted with an `entity_kind` other than `dataset` or `dataservice` (for example `distribution`)
- **THEN** the insert fails with an integrity error

#### Scenario: Invalid value_kind
- **WHEN** a proposal row is inserted with a `value_kind` other than `literal` or `uri` (for example `node`)
- **THEN** the insert fails with an integrity error

#### Scenario: Orphan proposal
- **WHEN** a proposal row is inserted with a `resource_pk` that has no `resource` row
- **THEN** the insert fails with an integrity error

#### Scenario: Usage columns on a new database
- **WHEN** `connect()` is called on a path where no file exists
- **THEN** `proposed_property_value` has the nullable columns `input_tokens`, `cached_tokens`, `output_tokens`, `cost_usd`, `latency_s` and `calls`

### Requirement: Proposals of one resource are replaced atomically
The module SHALL provide a function that takes a connection, a `resource_pk` and a list of proposals (entity id, entity kind, property URI, value, value kind, language or none, prompt name, prompt version, prompt SHA-256, model, a timezone-aware UTC time, and the optional usage figures input tokens, cached tokens, output tokens, estimated cost, latency and calls, each none when not given), and in one transaction deletes every `proposed_property_value` row of that resource and inserts the given ones. It SHALL commit on success and, on any error, roll back so that the previous proposals of the resource remain. Before writing anything it SHALL check every proposal in the list: a proposal whose `value_kind` is `uri` SHALL have no `lang`, and one whose `value_kind` is `literal` SHALL have a non-empty `lang`; a proposal whose `value`, `prompt_name`, `model` or `prompt_sha256` is empty SHALL be rejected too, as SHALL one with a negative usage figure (zero and none are allowed); on a violation it SHALL raise `ValueError` that names the offending proposal and states the reason, and leave the resource's previous proposals untouched. It SHALL touch no other resource's proposals and no other table. Calling it twice with the same input SHALL leave the same rows, and calling it with an empty list SHALL leave the resource with no proposals. The connection passed in SHALL have no pending writes: when `conn.in_transaction` is true the function SHALL raise `RuntimeError` before doing anything (`load_catalogue` is unchanged in this respect). Theme proposals are stored by the caller as `uri` rows holding the authority URI and no language, and keyword proposals as `literal` rows with a `lang`; apart from the pairing check above, the function stores what it is given and does not interpret it. The table itself SHALL NOT have a CHECK constraint on the pairing.

#### Scenario: First write
- **WHEN** the function is called for a resource with no proposals and three proposals
- **THEN** the table holds exactly those three rows for that resource, with every given field stored as given

#### Scenario: Same input twice
- **WHEN** the function is called twice for one resource with the same proposals
- **THEN** the resource's rows after the second call equal the rows after the first

#### Scenario: Replacement
- **WHEN** the function is called a second time for one resource with different proposals
- **THEN** only the second set remains for that resource

#### Scenario: Empty list
- **WHEN** the function is called with an empty list for a resource that has proposals
- **THEN** the resource has no proposals afterwards

#### Scenario: Other resources untouched
- **WHEN** the function replaces the proposals of one resource
- **THEN** the proposals of every other resource are unchanged

#### Scenario: Failure keeps the previous proposals
- **WHEN** the function is called with a list in which a later proposal violates a constraint (for example a bad `entity_kind`)
- **THEN** an error is raised, none of the new proposals is stored and the resource's previous proposals remain

#### Scenario: uri row with a language
- **WHEN** the function is called with a list in which one proposal has `value_kind` `uri` and a `lang`
- **THEN** a `ValueError` naming that proposal is raised, nothing is written and the resource's previous proposals remain

#### Scenario: Keyword literal without a language
- **WHEN** the function is called with a list in which one proposal has `value_kind` `literal` and no `lang` (or an empty one)
- **THEN** a `ValueError` naming that proposal is raised, nothing is written and the resource's previous proposals remain

#### Scenario: Violation after valid proposals
- **WHEN** the offending proposal is not the first of the list
- **THEN** none of the proposals before it is stored either, and the previous proposals remain

#### Scenario: Empty value or provenance
- **WHEN** the function is called with a list in which one proposal has an empty `value`, `prompt_name`, `model` or `prompt_sha256`
- **THEN** a `ValueError` naming that proposal and the empty field is raised, nothing is written and the resource's previous proposals remain

#### Scenario: Unknown resource
- **WHEN** the function is called with a `resource_pk` that has no `resource` row and a non-empty list
- **THEN** an integrity error is raised and nothing is stored

#### Scenario: Pending writes
- **WHEN** the function is called on a connection with a pending transaction
- **THEN** a `RuntimeError` is raised and the pending work is neither committed nor rolled back

#### Scenario: Naive timestamp
- **WHEN** a proposal's time is a naive `datetime`
- **THEN** a `ValueError` is raised and the previous proposals remain

#### Scenario: Negative usage figure
- **WHEN** the function is called with a list in which one proposal has a negative value in any of the six usage figures
- **THEN** a `ValueError` naming that proposal and the figure is raised, nothing is written and the resource's previous proposals remain

#### Scenario: Zero and absent figures
- **WHEN** the function is called with proposals whose usage figures are zero or none
- **THEN** they are stored as given

### Requirement: Proposals can be read back
The module SHALL provide a function that returns the stored proposals of one resource, with all the fields given when they were written, in a stable order. The time SHALL come back as an equal timezone-aware `datetime`. A resource with no proposals SHALL give an empty list.

#### Scenario: Round trip
- **WHEN** proposals are stored for a resource and then read
- **THEN** the returned proposals equal the stored ones, including `lang` (none for a theme, the tag for a keyword) and the timezone-aware time

#### Scenario: No proposals
- **WHEN** the proposals of a resource that has none are read
- **THEN** an empty list is returned

#### Scenario: Usage figures round trip
- **WHEN** proposals with usage figures are stored, read back and stored again
- **THEN** the figures are the same each time

### Requirement: Module documentation covers the proposal table
The module docstring of `catalogue_db.py` SHALL mention `proposed_property_value`, state that it references `resource` with `ON DELETE CASCADE`, say that a reload deletes the proposals of the resources it replaces, and say that the usage figures belong to a resource's theme or keyword proposal and are repeated on all its rows, so a total counts each `(resource_pk, property_uri)` once.

#### Scenario: Docstring
- **WHEN** the module docstring is read
- **THEN** it names `proposed_property_value`, says reloading removes proposals and gives the counting rule for the usage figures
