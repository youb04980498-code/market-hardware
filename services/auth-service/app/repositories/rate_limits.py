"""SQL on auth.rate_limits (fixed one-minute windows per hashed client bucket)."""


def hit(conn, bucket, window) -> int:
    return conn.execute('''INSERT INTO auth.rate_limits(bucket,window_start,hits) VALUES(%s,%s,1)
            ON CONFLICT(bucket) DO UPDATE SET window_start=excluded.window_start,
            hits=CASE WHEN auth.rate_limits.window_start=excluded.window_start THEN auth.rate_limits.hits+1 ELSE 1 END
            RETURNING hits''', (bucket, window)).fetchone()['hits']
