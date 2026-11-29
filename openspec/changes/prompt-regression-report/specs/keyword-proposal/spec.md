## ADDED Requirements

### Requirement: Prompt version of the keyword call
The keyword call SHALL use the `propose_keywords` prompt in the version the caller asks for or, when the caller
asks for none, in its active version. A version that cannot be loaded SHALL raise a prompt error, with no call and
no fallback to another version. Choosing a version SHALL NOT change the active version.

#### Scenario: No version asked for
- **WHEN** keywords are proposed without a version
- **THEN** the active version is called and the result records it

#### Scenario: Explicit version
- **WHEN** keywords are proposed with a version other than the active one
- **THEN** that version's text is called, the result records its version and sha256, and the active version is unchanged

#### Scenario: Unknown version
- **WHEN** keywords are proposed with a version that has no prompt file
- **THEN** a prompt error naming the version is raised and no call is made
