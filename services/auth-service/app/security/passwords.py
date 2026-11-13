"""Argon2id hashing. A dummy hash keeps login timing similar for unknown or inactive users."""
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

HASHER = PasswordHasher()
DUMMY = HASHER.hash(secrets.token_urlsafe(24))


def hash_password(password):
    return HASHER.hash(password)


def verify(row, password):
    valid = row is not None and row['is_active'] and row['password_hash'].startswith('$argon2id$')
    try:
        HASHER.verify(row['password_hash'] if valid else DUMMY, password)
    except (VerificationError, InvalidHashError):
        valid = False
    return valid
