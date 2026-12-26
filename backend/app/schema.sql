PRAGMA foreign_keys = ON;

CREATE TABLE users (
  id TEXT PRIMARY KEY, display_name TEXT NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE accounts (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
  cash_paise INTEGER NOT NULL CHECK (cash_paise >= 0));

CREATE TABLE assets (
  id TEXT PRIMARY KEY, name TEXT NOT NULL,
  aliases TEXT NOT NULL,  -- words a user may call it, separated by |
  kind TEXT NOT NULL CHECK (kind IN ('EQUITY','MUTUAL_FUND')),
  price_paise INTEGER NOT NULL CHECK (price_paise > 0),
  price_as_of TEXT NOT NULL);

CREATE TABLE holdings (
  account_id TEXT NOT NULL REFERENCES accounts(id),
  asset_id TEXT NOT NULL REFERENCES assets(id),
  units_micro INTEGER NOT NULL CHECK (units_micro >= 0),
  PRIMARY KEY (account_id, asset_id));

CREATE TABLE payees (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
  name TEXT NOT NULL, account_last4 TEXT NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1);

CREATE TABLE permissions (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
  capability TEXT NOT NULL CHECK (capability IN ('EXPLAIN','PREPARE','EXECUTE')),
  action TEXT NOT NULL CHECK (action IN ('*','BUY','SELL','SWITCH','TRANSFER')),
  expires_at TEXT, revoked_at TEXT, created_at TEXT NOT NULL);

CREATE TABLE spending_limits (
  user_id TEXT PRIMARY KEY REFERENCES users(id),
  per_txn_paise INTEGER NOT NULL CHECK (per_txn_paise > 0),
  daily_paise INTEGER NOT NULL CHECK (daily_paise >= per_txn_paise),
  policy_version INTEGER NOT NULL DEFAULT 1);

CREATE TABLE allowed_assets (
  user_id TEXT NOT NULL REFERENCES users(id),
  asset_id TEXT NOT NULL REFERENCES assets(id),
  PRIMARY KEY (user_id, asset_id));

CREATE TABLE allowed_payees (
  user_id TEXT NOT NULL REFERENCES users(id),
  payee_id TEXT NOT NULL REFERENCES payees(id),
  PRIMARY KEY (user_id, payee_id));

CREATE TABLE proposals (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
  raw_output TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('INVALID','NEEDS_INFO','ACCEPTED')),
  error_code TEXT, model TEXT NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE transactions (
  id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL REFERENCES proposals(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  canonical_json TEXT NOT NULL, details_hash TEXT NOT NULL,
  amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
  status TEXT NOT NULL CHECK (status IN
    ('PENDING','APPROVED','EXECUTED','BLOCKED','REJECTED','CANCELLED','EXPIRED','FAILED')),
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, executed_at TEXT);

CREATE TRIGGER transactions_details_frozen
BEFORE UPDATE OF canonical_json, details_hash, amount_paise, user_id, expires_at ON transactions
BEGIN SELECT RAISE(ABORT, 'transaction details are immutable'); END;

CREATE TABLE policy_evaluations (
  id INTEGER PRIMARY KEY, transaction_id TEXT NOT NULL REFERENCES transactions(id),
  stage TEXT NOT NULL CHECK (stage IN ('PREPARE','EXECUTE')),
  decision TEXT NOT NULL CHECK (decision IN ('ALLOW_WITH_APPROVAL','BLOCK')),
  results_json TEXT NOT NULL,
  policy_version INTEGER NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE approvals (
  id TEXT PRIMARY KEY,
  transaction_id TEXT NOT NULL UNIQUE REFERENCES transactions(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  details_hash TEXT NOT NULL, mac TEXT NOT NULL,
  approved_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT);

CREATE TABLE audit_log (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, user_id TEXT,
  event TEXT NOT NULL, severity TEXT NOT NULL CHECK (severity IN ('INFO','WARN','ALERT')),
  subject_id TEXT, data_json TEXT NOT NULL);

CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
