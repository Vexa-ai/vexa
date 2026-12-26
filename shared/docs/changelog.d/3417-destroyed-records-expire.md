- **The runtime's memory no longer grows with every bot it has removed.** The record of each destroyed workload
  was kept until the runtime restarted. It is now kept for a day, during which a repeated `DELETE` still answers
  `destroyed`, and then removed; after that the runtime answers 404 for it.
