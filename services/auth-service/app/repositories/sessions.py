"""SQL on auth.refresh_sessions (rotating refresh-token families)."""
from ..models.user import RefreshSessionRow


def insert(conn, session_id, family_id, user_id, token_hash, expires_at):
    conn.execute('''INSERT INTO auth.refresh_sessions(session_id,family_id,user_id,token_hash,expires_at)
        VALUES(%s,%s,%s,%s,%s)''', (session_id, family_id, user_id, token_hash, expires_at))


def lock_by_token_hash(conn, token_hash) -> RefreshSessionRow | None:
    return conn.execute('SELECT * FROM auth.refresh_sessions WHERE token_hash=%s FOR UPDATE', (token_hash,)).fetchone()


def revoke_family(conn, family_id):
    conn.execute('UPDATE auth.refresh_sessions SET revoked_at=coalesce(revoked_at,now()) WHERE family_id=%s', (family_id,))


def mark_rotated(conn, session_id, successor):
    conn.execute('UPDATE auth.refresh_sessions SET revoked_at=now(),rotated_to=%s WHERE session_id=%s',
                 (successor, session_id))


def revoke_family_of_token(conn, token_hash):
    conn.execute('''UPDATE auth.refresh_sessions SET revoked_at=coalesce(revoked_at,now())
                WHERE family_id IN (SELECT family_id FROM auth.refresh_sessions WHERE token_hash=%s)''',
                (token_hash,))
