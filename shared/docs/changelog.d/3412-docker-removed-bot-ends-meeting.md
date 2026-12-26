- **On Docker, a meeting whose bot container was removed by hand now ends.** A bot container removed by a person
  or a clean-up script read as running for ever, so no stopped event went out and its meeting stayed open. The
  runtime now reports such a workload as stopped with the reason `failed`, and its meeting ends.
