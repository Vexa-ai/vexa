- **The credential broker is not ready when its local store is opened with another key.** A store
  whose rows were all written under a different `store.key` now answers `/ready` with 503 and
  `kind: integrity`, instead of reporting ready while every stored connection fails and new rows are
  written that the right key cannot read. An empty store, and a store holding rows under the key it
  was opened with, stay ready; a store holding rows of two keys stays ready and logs one
  `broker_fault` line with kind `integrity_mixed`.
  **Before you upgrade:** a deployment that makes a new `store.key` on every render (`helm template`
  or a GitOps tool) sees its broker stay unready after the upgrade, and every Connections call fail,
  until the key that wrote the store is mounted again. Keep that key in a Secret of its own. If that
  key is lost, the stored connections cannot be read by any key: move `secrets.sqlite` out of the
  broker's state directory so it starts with an empty store, and each person connects their accounts
  again.
  **Before you upgrade:** a deployment rendered with `helm template` or a GitOps tool makes a new
  `store.key` on every render, so after the upgrade its broker stays unready and every Connections
  call fails until the key that wrote the store is mounted again. Put that key in a Secret and set
  `credentialBroker.existingSecret`. If that key is lost, the stored connections cannot be read by
  any key: move `secrets.sqlite` out of the broker's state directory so it starts with an empty
  store, and each person connects their accounts again.
