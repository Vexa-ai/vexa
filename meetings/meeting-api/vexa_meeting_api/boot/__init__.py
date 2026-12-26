"""Production start-up: read the deployment, wire real adapters, run the loops.

The only place that knows real adapters. `wiring.build_production_app` is its door for `__main__`,
`settings.database_url` for the operator commands in `maintenance`; nothing else imports it.
"""
