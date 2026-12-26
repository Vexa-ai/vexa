#!/bin/bash
# shared/checks/gates/schema_steps.sh · fails when core/sql changed without a step, or its ledger (core/sql/steps/ledger) has a hole. No database, no docker.
# The rules are core/tests/loading/files.py's; a step is written by core/sql/steps/new-step.
exec python3 "$(dirname "$0")/../../../core/tests/loading/files.py"
