"""What keeps the read log: the function and the two triggers on ``read_log`` (MIGRATION-0015).

An UPDATE is always refused. A DELETE is refused for a row whose ``keep_until`` is empty or still to come, and a
TRUNCATE while there is any such row. This holds for every login. The owner of the table and a superuser can
switch a trigger off, or drop the table; no trigger can prevent that.
"""

READ_LOG_FUNCTION = """
CREATE OR REPLACE FUNCTION read_log_keep_rows() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $fn$
DECLARE
    kept boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.keep_until <= now() THEN
            RETURN OLD;
        END IF;
    ELSIF TG_OP = 'TRUNCATE' THEN
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM ' || CAST(TG_RELID AS regclass)
                || ' WHERE keep_until IS NULL OR keep_until > now())' INTO kept;
        IF NOT kept THEN
            RETURN NULL;
        END IF;
    END IF;
    RAISE EXCEPTION 'read_log: a row is never changed, and not removed before its keep_until'
        USING ERRCODE = 'restrict_violation';
END
$fn$
"""

#: Name -> the statement that makes the trigger.
READ_LOG_TRIGGERS = {
    "read_log_rows": "CREATE TRIGGER read_log_rows BEFORE UPDATE OR DELETE ON read_log "
                     "FOR EACH ROW EXECUTE FUNCTION read_log_keep_rows()",
    "read_log_truncate": "CREATE TRIGGER read_log_truncate BEFORE TRUNCATE ON read_log "
                         "FOR EACH STATEMENT EXECUTE FUNCTION read_log_keep_rows()",
}
