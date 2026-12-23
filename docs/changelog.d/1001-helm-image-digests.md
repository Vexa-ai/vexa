- **Helm: an image can be pinned by digest (#1001).** `image.digest` selects `repository@sha256:…`; the
  chart does not render with a malformed digest, or with a digest and a tag together.
