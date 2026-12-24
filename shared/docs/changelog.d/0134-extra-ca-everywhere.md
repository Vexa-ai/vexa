- **`global.extraCA` reaches every Vexa Pod** and every Pod the runtime spawns. The runtime refuses at start a
  Secret-sourced CA key that names a model credential or a control-plane secret, since that key is
  mounted into every workload.
