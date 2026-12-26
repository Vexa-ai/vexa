# Vexa plugin for Claude Code

Claude Code plugin that connects the Vexa MCP server (meeting bot + transcripts for Google Meet, Microsoft Teams and Zoom) and ships two skills: working with meetings, and setup.

Install from the Claude plugin directory, or from this repo:

```
/plugin marketplace add Vexa-ai/vexa
/plugin install vexa@vexa
```

Configuration: a Vexa API key (hosted: https://vexa.ai/account; self-hosted: printed by `make all`), and optionally the MCP URL for a self-hosted stack.

The plugin has a version of its own, in `.claude-plugin/plugin.json` and in the marketplace file at the root: it changes when
the plugin changes, not with a release of Vexa.

Docs: https://docs.vexa.ai/vexa-mcp
