# keyword-proposal Specification

## Purpose

Propose additional `dcat:keyword` values for one Dataset or standalone Data Service from its title, description and
effective themes, and hand the validated result to the caller (ADR-0017).

## Requirements

### Requirement: Existing keywords and the cap
The system SHALL read the `dcat:keyword` literal values of the resource's own entity (any language). When 10 or
more non-blank keywords exist, no call SHALL be made and the result SHALL be `skipped` without a warning.
Otherwise the call SHALL ask for between 1 and (10 minus the existing count) new keywords and SHALL list the
existing keywords so they are not repeated. A resource with no own entity or no title SHALL be skipped with a
warning and no call, as for themes.

#### Scenario: Cap reached
- **WHEN** the resource has 10 keywords
- **THEN** no call is made and the result is `skipped` with no warning

#### Scenario: Keywords in another language count
- **WHEN** the resource has 6 English and 4 French keywords
- **THEN** no call is made

#### Scenario: Remaining count
- **WHEN** the resource has 3 keywords
- **THEN** the call asks for up to 7 additional keywords and lists the 3 existing ones

### Requirement: Theme context
The keyword call SHALL receive the labels of the effective themes: the existing in-vocabulary themes plus the themes
just proposed. When the theme call failed (`error`) or no theme result is given, the call SHALL be made without
theme context.

#### Scenario: Themes present
- **WHEN** the resource has the existing theme `ENVI` and `AGRI` was just proposed
- **THEN** the rendered prompt contains the labels of both

#### Scenario: Theme call failed
- **WHEN** the theme result is `error`
- **THEN** the keyword call is still made and the rendered prompt has no theme labels, even if the resource
  has existing themes

### Requirement: Language of the keywords
The working language and the title and description sent SHALL follow the same rule as the theme proposal. The model
SHALL be asked to write the keywords in English, translating when the title and description are not in English, and
the keywords SHALL always be returned with the language `en`, whatever the language or tag of the title. The prompt
SHALL NOT be given a language, and the answer SHALL NOT carry one.

#### Scenario: Tagged title
- **WHEN** the English title is tagged `eng`
- **THEN** the result language is `en`

#### Scenario: Title in another language
- **WHEN** the title is German, tagged `deu`
- **THEN** the result language is `en`

#### Scenario: Machine-translated tag
- **WHEN** the chosen title is tagged `bg-t-en-t0-mtec`
- **THEN** the result language is `en`

#### Scenario: Untagged title
- **WHEN** the title has no tag
- **THEN** the result language is `en` and no language is inferred or logged

#### Scenario: No language in the prompt
- **WHEN** the keyword prompt is rendered for any resource
- **THEN** the user text has no language line and the call asks for English keywords

### Requirement: Validation of the answer
Each returned keyword SHALL be trimmed and dropped when empty. A keyword equal, ignoring case, to an existing or
an already kept keyword SHALL be dropped. The case SHALL be kept. When more remain than were asked for, the list
SHALL be cut to that number, in the model's order, with a WARNING.

#### Scenario: Valid answer
- **WHEN** the model answers `["Air quality", "Noise"]`
- **THEN** both are returned unchanged

#### Scenario: Duplicates and blanks
- **WHEN** the resource has `Air quality` and the model answers `[" air QUALITY ", "", "  ", "Noise", "noise"]`
- **THEN** only `Noise` is returned

#### Scenario: Over the cap
- **WHEN** the resource has 8 keywords and the model answers 3 new ones
- **THEN** the first 2 are returned, with a warning that the list was cut

### Requirement: Retry on an empty result
When nothing valid is left after validation, the call SHALL be repeated up to 3 times (at most 4 calls); still
empty gives an `error` result and an ERROR log naming the resource. A failed call SHALL end at once as `error`.

#### Scenario: All duplicates then success
- **WHEN** the first answer only repeats existing keywords and the second has a new one
- **THEN** 2 calls are made and the result is `ok`

#### Scenario: Retries exhausted
- **WHEN** four answers in a row leave nothing valid
- **THEN** exactly 4 calls are made and the result is `error` with no keywords

### Requirement: Result for the caller
The result SHALL hold the resource id, the status, the new keywords (empty unless `ok`), their language (`en`), the
prompt name, version, sha256 and model (absent when no call was made), the number of calls and the issues. Nothing
SHALL be written to the database.

#### Scenario: Nothing stored
- **WHEN** keywords are proposed
- **THEN** the database has no new row

#### Scenario: Language of an ok result
- **WHEN** keywords are proposed for any resource and the result is `ok`
- **THEN** the result language is `en`

### Requirement: Keywords outside the English alphabet are reported
Nothing can prove that the model wrote English, so when a kept keyword has a letter outside the plain English
alphabet (Cyrillic, accented letters) the result SHALL carry one WARNING naming those keywords. The keywords SHALL
still be kept and stored with the language `en`. A keyword of plain English letters, digits and punctuation SHALL
raise no such warning.

#### Scenario: Cyrillic keyword
- **WHEN** the model answers `["данни", "Noise"]`
- **THEN** both keywords are returned and one warning names `данни` and not `Noise`

#### Scenario: Plain English
- **WHEN** the model answers `["Air quality", "NO2 - hourly (EU)"]`
- **THEN** no warning is added

### Requirement: Existing keywords are not repeated as translations
The call SHALL tell the model that the listed existing keywords are in any language and must not be repeated, not
even with different capitalisation or as a translation into English.

#### Scenario: Existing keyword in another language
- **WHEN** the resource has the keyword `Wasserqualität`
- **THEN** the rendered prompt lists it and says not to repeat existing keywords as a translation into English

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
