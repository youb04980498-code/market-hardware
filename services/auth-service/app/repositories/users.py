"""SQL on auth.users, auth.roles and auth.user_roles. Each function runs inside the caller's transaction."""
from ..models.user import UserRow


def insert(conn, username, email, first_name, last_name, password_hash) -> UserRow:
    return conn.execute('''INSERT INTO auth.users(username,email,first_name,last_name,password_hash,is_active)
        VALUES(%s,%s,%s,%s,%s,true) RETURNING *''',
        (username, email, first_name, last_name, password_hash)).fetchone()


def grant_customer_role(conn, user_id):
    conn.execute("INSERT INTO auth.user_roles(user_id,role_id) SELECT %s,role_id FROM auth.roles WHERE name='customer'", (user_id,))


def role_names(conn, user_id) -> list[str]:
    return [r['name'] for r in conn.execute('''SELECT r.name FROM auth.roles r
        JOIN auth.user_roles ur USING(role_id) WHERE ur.user_id=%s ORDER BY r.name''', (user_id,))]


def by_username(conn, username) -> UserRow | None:
    return conn.execute('SELECT * FROM auth.users WHERE username=%s', (username,)).fetchone()


def active_by_id(conn, user_id) -> UserRow | None:
    return conn.execute('SELECT * FROM auth.users WHERE user_id=%s AND is_active', (user_id,)).fetchone()


def active_with_session(conn, user_id, session_id) -> UserRow | None:
    return conn.execute('''SELECT u.* FROM auth.users u JOIN auth.refresh_sessions s USING(user_id)
            WHERE u.user_id=%s AND u.is_active AND s.session_id=%s AND s.revoked_at IS NULL AND s.expires_at>now()''',
            (user_id, session_id)).fetchone()
