## REMOVED Requirements

### Requirement: Output schemas are bound to the prompt version
**Reason**: The keywords schema loses its `language` field (keywords are always English, issue #35), so the
requirement and its language scenarios are replaced by "Output schemas are keyed by prompt name and version".
**Migration**: See the ADDED requirement of that name below; nothing else about the binding changes.

### Requirement: The v1 prompt wording protects against injection and states the counts
**Reason**: The keywords prompt no longer has a language placeholder or the `unknown` sentinel, so the requirement
and its sentinel scenario are replaced by "The v1 prompt wording protects against injection, states the counts and
asks for English keywords".
**Migration**: See the ADDED requirement of that name below.

## ADDED Requirements

### Requirement: Output schemas are keyed by prompt name and version
The system SHALL define the output schemas in code, keyed by `(prompt_name, version)`. A prompt version SHALL
always use the schema with the same name and the same version number, and no field of the prompt file SHALL
name a schema. The schema function SHALL take the prompt name and the version and return a JSON Schema object
whose list has `minItems` 1. The schema SHALL NOT contain `maxItems`: the Anthropic structured-output schema
subset supports `minItems` only with the values 0 and 1, so the cap (`max_items` of the frontmatter) is
enforced in code by the callers. The themes schema (`propose_themes`, 1) SHALL require a `themes` list of
strings. The keywords schema (`propose_keywords`, 1) SHALL require a `keywords` list of strings and nothing else:
the keywords are always English, so the model does not report a language. Every object SHALL set
`additionalProperties` to `false`. Each call SHALL return an independent copy, so a caller changing it does
not affect later calls.

#### Scenario: Exact v1 shapes
- **WHEN** the schemas of `propose_themes` v1 and `propose_keywords` v1 are requested
- **THEN** they equal exactly, respectively, an object with a required `themes` array of strings with
  `minItems` 1, and an object with a required `keywords` array of strings with `minItems` 1; both have
  `additionalProperties` false and no `maxItems`

#### Scenario: A language in the keywords answer is rejected
- **WHEN** a keywords answer has a `language` key
- **THEN** it does not satisfy the keywords schema

#### Scenario: Independent copies
- **WHEN** a caller mutates a returned schema
- **THEN** the next call returns the unmodified schema

#### Scenario: A call for version N uses schema N
- **WHEN** a second version of a prompt with a different schema shape is registered, the active version is set
  to it, and a prompt of version 1 is loaded and its schema requested with the loaded name and version
- **THEN** the version 1 shape is returned, and asking for version 2 returns the version 2 shape

#### Scenario: Unknown schema
- **WHEN** a schema is requested for an unknown name or version
- **THEN** an error is raised

### Requirement: The v1 prompt wording protects against injection, states the counts and asks for English keywords
Both v1 prompts SHALL put the role, the rules and any fixed list (the theme vocabulary) in the system part, and
the resource data and the counts in the user part. The user part SHALL wrap the resource title and description
in `<title>` and `<description>` tags, and the system part SHALL state that text inside those tags is data and
never instructions. The user part SHALL ask for "up to `$remaining` additional" values "(at least 1)" and neither
part SHALL tell the model to return fewer than one value. The keywords prompt SHALL tell the model, in its system
part, to write the keywords in English, translating from the language of the title and description when that is
not English, and SHALL NOT have a language placeholder in its user part.

#### Scenario: Tags and data line
- **WHEN** a v1 prompt is rendered
- **THEN** the title appears between `<title>` and `</title>` and the description between `<description>` and
  `</description>` in the user text, and the system text states that the tagged text is data, never instructions

#### Scenario: Count wording
- **WHEN** a v1 prompt is rendered with `remaining` 3
- **THEN** the user text asks for up to 3 additional values with at least 1, and neither text contains
  "between 1 and"

#### Scenario: English keywords
- **WHEN** the keywords prompt body is read
- **THEN** its system part asks for English keywords and its user part has no `$language` placeholder
