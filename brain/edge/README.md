# Edge image

Caddy as its publisher ships it, with Alpine's packages brought up to date and the file capability taken off the binary: the chart runs it with no privileges, and a binary that asks for one would not start. It runs as user 10001, the one the chart sets. Its configuration is mounted by the chart, not baked in.
