# MQA Advisor

This app recommends how to improve the metadata quality of a data.europa.eu catalogue. It reads the catalogue's resources from the SQLite database (built by `pipeline.py`) and, using the MQA Properties, finds what is missing or wrong. The terms below are shared with the MQA_test project this was split from.

## Language

### DCAT-AP Resources

**Dataset**:
A described collection of data sources published under DCAT-AP, evaluated as its own scored entity and as the parent of Distributions and embedded Data Services.

**Distribution**:
One accessible representation of a Dataset (files containing data or specific URL), evaluated as its own scored entity.

**Embedded Data Service**:
A Data Service reached via a Distribution's `dcat:accessService`. Rolled into its parent Dataset's Dataset Final Score, never scored as a Catalogue member in its own right.
_Avoid_: dataset-level data service (a Data Service is never a direct child of a Dataset — only of a Distribution)

**Standalone Data Service**:
A Data Service that sits directly under a Catalogue, with no parent Dataset. Scored independently and included in Catalogue Score alongside Dataset Final Scores.

**Catalogue**:
A collection of Datasets and Standalone Data Services published by one data provider.

**Deprecated Distribution**:
A Distribution whose: 
* `adms:status` = `<http://purl.org/adms/status/Deprecated>`, or 
* `adms:status` = `<http://publications.europa.eu/resource/authority/dataset-status/DEPRECATED>`
is marked as deprecated. Excluded entirely: not evaluated, not counted in its parent Dataset's distribution average, not counted in Coverage. A Dataset whose distributions are *all* deprecated is dropped from Catalogue aggregation entirely — distinct from a Dataset with zero distributions, which still scores via its own Entity Score alone.

### Database storage

**Core entity**:
A Dataset, Distribution or Data Service node of a fetched file. Only core entities have rows in `property_value` (`entity_kind` is `dataset`, `distribution` or `dataservice`).

**Auxiliary node**:
Any other node of a fetched file's `@graph` (a `dct:PeriodOfTime`, a legal resource, a contact point, a licence...). It describes a property of a core entity, not a resource, so it has no rows: the property that reaches it holds it as a **node value**. Being a URI or a bnode makes no difference.
_Avoid_: bnode (most auxiliary nodes are URIs, and a core Distribution can be a bnode)

**Node value**:
The `value` of a `property_value` row whose `value_kind` is `node`: the auxiliary node's content as JSON-LD expanded-form JSON (full-URI keys, every value a list, `@id` only for a URI node). It is the only way to store several facts in one value; read it with SQLite's `json_extract`.

### MQA Properties

**Property**:
The smallest unit this methodology scores: one check against one DCAT-AP field on one resource (e.g. "is `dct:title` set"). Binary result — 1 if fulfilled, 0 if not.
_Avoid_: metric, indicator (both appear in source material for the same concept; this project standardizes on Property)

**Importance**:
The tier a Property belongs to — Mandatory, Recommended, or Optional — which determines its Weight.
_Avoid_: Relevance, Layer (synonyms used inconsistently across the source spreadsheet and methodology doc)

**Weight**:
The numeric value attached to a Property's Importance: 1.0 (Mandatory), 0.5 (Recommended), 0.25 (Optional).

### Proposals

**Proposal**:
A `dcat:theme` or `dcat:keyword` value the LLM suggests adding to a Dataset or standalone Data Service, stored in `proposed_property_value`. It never changes the resource's own `property_value` rows, and it is deleted with the resource when the catalogue is reloaded.
_Avoid_: recommendation (the later, broader advice built on the Properties), suggestion

**Theme proposal**, **Keyword proposal**:
All the Proposals of one Property (`dcat:theme` or `dcat:keyword`) that one run obtains for one resource. Always say "theme" or "keyword": a **Proposal** alone is a single value.

**Proposal usage**:
What it cost to obtain a theme proposal or a keyword proposal: input, cached and output tokens, estimated cost in USD, latency and number of calls, retries included. It is stored on the Proposal rows (`input_tokens`, `cached_tokens`, `output_tokens`, `cost_usd`, `latency_s`, `calls`; NULL on rows written before these columns existed). The figures are not per row: they are repeated on every row of the same resource and Property, so to total them count each `(resource_pk, property_uri)` once; never SUM over all rows.

**Enrichment**:
Asking for Proposals even when the resource already has values for the Property, up to a cap (5 themes, 10 keywords counting the existing ones). Not gap filling: a resource with some themes still gets more.

**Effective themes**:
The in-vocabulary themes of a resource after the theme step: its existing themes that are in the EU `data-theme` vocabulary plus the themes just proposed. They are the context of the keyword call.

**Prompt version**:
One immutable file `prompts/{prompt_name}/v{N}.md`, with the model, parameters and output schema it was written for. A Proposal records the prompt name, version and content hash that produced it.
