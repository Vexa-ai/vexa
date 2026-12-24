- **A calendar sync that fails on our side says so.** Before, every failure of a sync showed "the feed couldn't be
  parsed as an ICS calendar", also when the feed was fine and the fault was ours. That message now stands only for
  a feed that cannot be read; a fault of ours says that it is tried again on the next pass, and is logged. A sync
  whose meetings were written no longer shows an error when only the live refresh of the list failed.
