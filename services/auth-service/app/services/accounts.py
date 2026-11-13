"""Registration, login and refresh-token rotation. Reusing a revoked token revokes its whole family."""
import hashlib
import secrets
import time
from datetime import timedelta
from uuid import uuid4

from market_common.common import access_token, event, now

from ..core.config import access_token_seconds, rate_limit_per_minute
from ..core.database import transaction
from ..exceptions.errors import rate_limited, unauthenticated
from ..repositories import rate_limits, sessions, users
from ..security.passwords import hash_password, verify


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def rate_limit(request, action):
    bucket = hashlib.sha256((action + ':' + request.client.host).encode()).hexdigest()
    window = int(time.time()) // 60
    with transaction() as conn:
        hits = rate_limits.hit(conn, bucket, window)
    if hits > rate_limit_per_minute():
        rate_limited()


def public_user(conn, row):
    names = users.role_names(conn, row['user_id'])
    return {key: row[key] for key in ['user_id', 'username', 'email', 'first_name', 'last_name']} | {
        'roles': ['staff' if name == 'operator' else name for name in names]}


def token_pair(conn, row, family=None):
    session_id = uuid4()
    refresh = secrets.token_urlsafe(48)
    sessions.insert(conn, session_id, family or session_id, row['user_id'], token_hash(refresh), now() + timedelta(days=7))
    return {'access_token': access_token(row, session_id), 'refresh_token': refresh,
            'token_type': 'bearer', 'expires_in': access_token_seconds()}, session_id


def register(body):
    password = hash_password(body.password)
    with transaction() as conn:
        row = users.insert(conn, body.username.lower(), body.email.lower(), body.first_name, body.last_name, password)
        users.grant_customer_role(conn, row['user_id'])
        event(conn, 'auth', 'auth.user_registered', 'user', row['user_id'], {'user_id': row['user_id']})
        return public_user(conn, row)


def login(body):
    with transaction() as conn:
        row = users.by_username(conn, body.username.lower())
    if not verify(row, body.password):
        unauthenticated()
    with transaction() as conn:
        result, _ = token_pair(conn, row)
        return result


def rotate(supplied):
    result = None
    with transaction() as conn:
        session = sessions.lock_by_token_hash(conn, token_hash(supplied))
        if session and session['revoked_at'] is not None:
            # Reuse revokes every successor in the family; commit revocation before returning 401.
            sessions.revoke_family(conn, session['family_id'])
        elif session and session['expires_at'] > now():
            row = users.active_by_id(conn, session['user_id'])
            if row:
                result, successor = token_pair(conn, row, session['family_id'])
                sessions.mark_rotated(conn, session['session_id'], successor)
    if result is None:
        unauthenticated()
    return result


def logout(supplied):
    with transaction() as conn:
        if supplied:
            sessions.revoke_family_of_token(conn, token_hash(supplied))
