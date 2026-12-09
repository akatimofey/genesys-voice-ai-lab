# First inbound DEV flow example

Build this original worksheet in Architect and save it under a DEV-only name. The action names and outputs use the published Genesys UI contract. Actual flow validation, publication and telephony assignment require the owner's DEV authorization. [Call Audio Connector action](https://help.genesys.cloud/articles/call-audio-connector-action/)

```mermaid
flowchart TD
  Call[Dedicated synthetic test number] --> A[Call Audio Connector: DEV Voice AI Lab]
  A -->|Success| D{LabEscalationRequired}
  D -->|false| N[Closing prompt and disconnect]
  D -->|true| T[Transfer to approved DEV test queue]
  D -->|unset or unexpected| F[Generic fallback]
  A -->|Failure| F
  F --> T
  T -->|Failure| E[Short prompt and disconnect]
```

Create `Flow.LabEscalationRequired` and `Flow.LabEscalationReason` as String variables. Map the corresponding `ESCALATION_REQUIRED` and `ESCALATION_REASON` outputs. Set `AI_VENDOR` to `openai`, `LANGUAGE` to `en-US`, and Connector ID to `lab-openai`. Map failure `errorType` to `Task.LabConnectorErrorType` and `errorMessage` to `Task.LabConnectorErrorMessage`. Preserve the failure message as a diagnostic only. Use a fixed test queue variable selected by the Architect engineer. Do not copy model outputs into participant data for this smoke test.
