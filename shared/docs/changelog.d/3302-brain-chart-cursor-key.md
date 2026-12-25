- **Brain chart 0.2.44: several API pods need one cursor key.** With `api.replicas` above 1 and no `secrets.cursorKey`, each pod
  sealed page cursors with its own random key, so a next page served by the other pod, or after a restart, was refused. The chart
  now stops the render in that case and says so, and a `helm upgrade` of such an install stops before it changes anything. Make
  the key and name it before upgrading:
  `kubectl create secret generic brain-cursor --from-file=cursor.key=<a file holding a Fernet key>` and `secrets.cursorKey: {name: brain-cursor}`
  (the chart's guide shows how to make the key). One API pod renders without it, but its cursors still end at each restart and roll.
