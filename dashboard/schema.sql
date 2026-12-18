CREATE DATABASE IF NOT EXISTS stuxnet_auth CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE stuxnet_auth;

CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(64) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role VARCHAR(32) NOT NULL DEFAULT 'admin',
  last_login DATETIME NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Format password_hash: scrypt:<n>:<r>:<p>:<salt_hex>:<hash_hex>
-- Contoh pembuatan hash (Python 3):
--   import hashlib, os
--   salt = os.urandom(16)
--   dk = hashlib.scrypt(b"password", salt=salt, n=16384, r=8, p=1, dklen=32)
--   print(f"scrypt:16384:8:1:{salt.hex()}:{dk.hex()}")
