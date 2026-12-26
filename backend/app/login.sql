-- IF NOT EXISTS: these tables are also added to a database made before login existed.
CREATE TABLE IF NOT EXISTS logins (
  user_id TEXT PRIMARY KEY REFERENCES users(id),
  username TEXT NOT NULL UNIQUE,  -- always lower case
  password_hash TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,  -- the token itself exists only in the user's browser
  user_id TEXT NOT NULL REFERENCES users(id),
  csrf_token TEXT NOT NULL, expires_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS failed_logins (username TEXT NOT NULL, at TEXT NOT NULL);
