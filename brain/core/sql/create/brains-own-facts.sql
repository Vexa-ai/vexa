-- Who writes the Facts in the Brain's own name: that a Node was made or changed, that a Right was given or taken, that an erase was done.
-- Only the user core_facts may write one (access/guard-facts.sql). Nobody connects as this user, so the three functions it owns are the only way there is, for
-- the owner of the database too. Another such function gets a line here. A step that changes one of the three opens and closes this in the same way.
GRANT core_facts TO core_owner WITH SET TRUE, INHERIT FALSE;
SET ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_facts;               -- PostgreSQL asks it of whoever a function is given to

ALTER FUNCTION core_fact_of_node() OWNER TO core_facts;
ALTER FUNCTION core_fact_of_link() OWNER TO core_facts;
ALTER FUNCTION core_add_fact(uuid, text, jsonb) OWNER TO core_facts;

SET ROLE core_facts;
GRANT EXECUTE ON FUNCTION core_add_fact(uuid, text, jsonb) TO core_owner;

-- From here on nobody can become core_facts, and it can make nothing.
SET ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_facts;
RESET ROLE;
REVOKE core_facts FROM core_owner;
