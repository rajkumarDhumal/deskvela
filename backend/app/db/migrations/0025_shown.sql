-- Tasks that the user showed once, to be repeated by name.
CREATE TABLE shown_tasks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    steps      TEXT NOT NULL,  -- JSON: a list of {do, app, what}
    created_at TEXT NOT NULL
);
