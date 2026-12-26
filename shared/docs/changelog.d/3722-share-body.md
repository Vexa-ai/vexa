- **A share with a list of addresses is a restricted one.** `POST /meetings/{id}/share` with `allowed_emails` and no
  `mode` makes a `restricted` grant. A body that is not a JSON object, or a list of blanks with no `mode`, is answered
  `422` and makes none; an empty body takes the defaults.
