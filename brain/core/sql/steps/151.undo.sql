-- The way back of step 141: the size rows and the classes of tables dropped. Nothing else was changed by 141.
SET ROLE core_owner;

DROP FUNCTION core_report.size_rows();
DROP FUNCTION core_report.rows_about(regclass);
DROP FUNCTION core_report.kind_name(text);
DROP FUNCTION core_report.writer_class(text);
DROP FUNCTION core_table_class();
