-- One-time MySQL setup for QBank. Run it as the MySQL root user, for example in MySQL
-- Workbench (open this file, then press the lightning-bolt Execute button).
--
-- Before running: replace CHANGE_THIS_PASSWORD with a password of your own. Put the same
-- password in DATABASE_URL in .env. If it contains @ : / or %, write those as %40 %3A %2F %25
-- in the URL.

CREATE DATABASE IF NOT EXISTS qbank
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

-- The app signs in as this user, which can reach the qbank database and nothing else.
CREATE USER IF NOT EXISTS 'qbank_app'@'localhost' IDENTIFIED BY 'CHANGE_THIS_PASSWORD';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES
  ON qbank.* TO 'qbank_app'@'localhost';
