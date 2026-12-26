-- IF NOT EXISTS: these tables are also added to a database made before the log was linked.
CREATE TABLE IF NOT EXISTS audit_links (
  seq INTEGER PRIMARY KEY,  -- the same number as in audit_log
  link TEXT NOT NULL);      -- signs the entry together with the link before it

-- One row: where the log ends. Without it, removing the newest entries would not be noticed.
CREATE TABLE IF NOT EXISTS audit_end (
  id INTEGER PRIMARY KEY CHECK (id = 1), seq INTEGER NOT NULL, link TEXT NOT NULL,
  since TEXT NOT NULL,          -- when linking started
  older INTEGER NOT NULL,       -- entries that already existed then
  signature TEXT NOT NULL);
