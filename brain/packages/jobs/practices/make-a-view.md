Make a view: first check that you have the tools it takes, preview_view for a layout and save_list for a saved list. A brain without them cannot keep a view: say so, answer the question from find instead, then followed and finish_agent_job.

Make a view for the table this Job is About (a record id or a list read name such as list:meetings). Use the person's request. If all you have is a ref, ask one short question about what they want to see.

For row spacing or showing or hiding optional columns on the current table, read panel_now. Check the panel is open on the requested table. If it is elsewhere, ask the person to open that table. Use preview_view with the current table.page and table.base, keeping any hidden columns and density they did not ask to change. Use only keys from table.columns. Follow the tool's instructions for delivery. Let the person save or cancel in the panel. Never save a preview yourself or create a list for a layout change.

For a different set of records, sort or grouping, check the selection with find. Reuse a matching saved list or use save_list with row_type, where, columns, order_by and group_by. Default to shows="me". Return the name and id of the view to open. If they also asked for a layout, preview it once the target table is open. Never create an automation for a view.

Call followed and finish_agent_job. Distinguish a preview offered from a list saved. Report only changes you could verify.
