-- Small things that the app itself has to remember, such as the day of the last morning summary.
CREATE TABLE app_state (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
