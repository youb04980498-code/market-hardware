"""SQL on inventory.warehouses. Locking a warehouse row serializes restocks (capacity checks) inside it."""
from ..models.stock import WarehouseRow


def lock(conn, warehouse_id):
    return conn.execute('SELECT warehouse_id FROM inventory.warehouses WHERE warehouse_id=%s FOR UPDATE', (warehouse_id,)).fetchone()


def by_name(conn, name) -> WarehouseRow | None:
    return conn.execute('SELECT * FROM inventory.warehouses WHERE name=%s', (name,)).fetchone()


def insert(conn, name, city, capacity_units, classification) -> WarehouseRow:
    return conn.execute('INSERT INTO inventory.warehouses(name,city,capacity_units,classification) VALUES(%s,%s,%s,%s) RETURNING *',
                        (name, city, capacity_units, classification)).fetchone()


def summary(conn, include_test):
    return conn.execute("""SELECT w.*,coalesce(sum(s.quantity),0) AS physical,
            coalesce(sum(s.reserved_quantity),0) AS reserved,
            coalesce(sum(s.quantity-s.reserved_quantity),0) AS available,
            count(*) FILTER(WHERE s.quantity-s.reserved_quantity<=5) AS low_stock_count,
            CASE WHEN w.capacity_units>0 THEN round(100.0*coalesce(sum(s.quantity),0)/w.capacity_units,2) END AS utilization_percent
            FROM inventory.warehouses w LEFT JOIN inventory.stock s USING(warehouse_id)
            WHERE (%s OR w.classification='OPERATIONAL') GROUP BY w.warehouse_id ORDER BY w.warehouse_id""", (include_test,)).fetchall()
