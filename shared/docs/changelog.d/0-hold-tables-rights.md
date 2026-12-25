- **Legal holds and retention work after an upgrade without a hand on the database.** On its first start the new
  version lets the service that deletes meetings use the new hold, retention and read-log tables. When a right is
  missing, the start stops and says which right and how to give it, and the meeting service reports itself not
  ready, saying what to give, instead of refusing every deletion.
