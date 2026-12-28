-- Names of programs that were misheard, and what the user really meant.
CREATE TABLE heard_names (
    heard      TEXT PRIMARY KEY,  -- lower case, only letters and digits
    shown      TEXT NOT NULL,     -- as it was heard
    meant      TEXT NOT NULL,     -- the name of the program
    created_at TEXT NOT NULL
);
