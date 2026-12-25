- **Starting or stopping a bot no longer waits for the receiver of the runtime's events, and the events keep
  their order.** The runtime sent each workload event inside the create or stop request, so a slow receiver
  made those requests slower, and an event retried after a refusal could arrive after a later one. Events now go
  out from a few sender threads, each workload's always through the same one, in the order they were made, and
  a workload's later events wait until an earlier one is accepted. A stop of a bot that had already failed or run out of memory now keeps that reason instead of
  `stopped`.
