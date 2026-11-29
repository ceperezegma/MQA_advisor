## MODIFIED Requirements

### Requirement: Theme call
When fewer than 5 existing themes count, the system SHALL call the `propose_themes` prompt, in the version the
caller asks for or, when the caller asks for none, in its active version, with the vocabulary entries, the title,
the description, the existing in-vocabulary themes and the number of new themes asked for (5 minus the existing
count). A version that cannot be loaded SHALL raise a prompt error, with no call and no fallback to another
version. Choosing a version SHALL NOT change the active version. When 5 or more existing themes count, no call
SHALL be made and the result SHALL be `skipped` without a warning.

#### Scenario: Cap already reached
- **WHEN** the resource has 5 in-vocabulary themes
- **THEN** no call is made and the result is `skipped` with no warning

#### Scenario: Remaining count in the prompt
- **WHEN** the resource has 2 in-vocabulary themes
- **THEN** the call asks for up to 3 additional themes and lists the 2 existing ones

#### Scenario: No version asked for
- **WHEN** themes are proposed without a version
- **THEN** the active version is called and the result records it

#### Scenario: Explicit version
- **WHEN** themes are proposed with a version other than the active one
- **THEN** that version's text is called, the result records its version and sha256, and the active version is unchanged

#### Scenario: Unknown version
- **WHEN** themes are proposed with a version that has no prompt file
- **THEN** a prompt error naming the version is raised and no call is made
