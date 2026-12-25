- **A custom service's unusable token answer is a typed fault, not a 500.** When a token endpoint
  answers JSON that is not an object, a `token_type` that is not a string or a `scope` that is not
  a string, a call or a consent callback answers 502 with reason `provider_error` and records the failure,
  instead of a bare 500.
