## MODIFIED Requirements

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

## ADDED Requirements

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
