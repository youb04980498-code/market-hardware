import { useState } from "react";
import ReturnsPanel from "../ReturnsPanel";
import { Link } from "react-router-dom";
import { PackageCheck, TriangleAlert, Timer } from "lucide-react";
import { useAdminResource } from "../useAdminResource";
import {
  PageHeader,
  Kpi,
  Panel,
  Refresh,
  ResourceState,
  Badge,
  Tabs,
  Drawer,
  Fact,
  DateRange,
  type Range,
} from "../components";
import { dateTime, integer } from "../data";
import {
  alertLabels,
  advanceShipment,
  hours,
  isLate,
  logisticsAlerts,
  logisticsOverview,
  nextStatus,
  pickShipment,
  rate,
  shipmentDetail,
  shipmentLabels,
  shipmentsInProgress,
} from "../../features/logistics/model";
import { ShipmentTimeline } from "../../features/logistics/ShipmentTimeline";

const OPEN = [
  "PENDING",
  "PICKING",
  "PACKED",
  "SHIPPED",
  "IN_TRANSIT",
  "OUT_FOR_DELIVERY",
  "DELIVERY_FAILED",
];

function last30Days(): Range {
  const end = new Date();
  end.setUTCHours(0, 0, 0, 0);
  end.setUTCDate(end.getUTCDate() + 1);
  const from = new Date(end);
  from.setUTCDate(from.getUTCDate() - 30);
  return {
    from: from.toISOString().slice(0, 10),
    to: end.toISOString().slice(0, 10),
  };
}

function ParcelInspector({
  id,
  onClose,
  onChanged,
}: {
  id: number;
  onClose: () => void;
  onChanged: () => void;
}) {
  const detail = useAdminResource(() => shipmentDetail(id), String(id), 10000);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const s = detail.data;
  const target = s ? nextStatus(s.status) : null;
  const openTasks = s?.items.some((i) => i.picking_status === "OPEN") ?? false;
  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      detail.retry();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Action impossible");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Drawer
      title={"Colis #" + id}
      subtitle={s ? "Commande #" + s.order_id : undefined}
      onClose={onClose}
    >
      <ResourceState {...detail} />
      {s && (
        <>
          <div className="fact-grid">
            <Fact label="Statut" value={shipmentLabels[s.status] ?? s.status} />
            <Fact label="Entrepôt" value={s.warehouse_name} />
            <Fact label="Transporteur" value={s.carrier_name} />
            <Fact
              label="Promesse"
              value={
                s.promised_at
                  ? dateTime(s.promised_at)
                  : "À la remise au transporteur"
              }
            />
            <Fact
              label="Prochaine étape simulée"
              value={s.next_step_at ? dateTime(s.next_step_at) : "Aucune"}
            />
            {s.order_sync_error && (
              <Fact label="Refus d'Orders" value={s.order_sync_error} />
            )}
          </div>
          <div className="drawer-section">
            <h3>Préparation</h3>
            {s.items.map((i) => (
              <Fact
                key={i.product_id}
                label={`${i.quantity} × produit #${i.product_id}`}
                value={i.picking_status === "PICKED" ? "Préparé" : "À préparer"}
              />
            ))}
          </div>
          <div className="command-actions">
            {s.status === "PICKING" && openTasks && (
              <button
                className="admin-button"
                disabled={busy}
                onClick={() => act(() => pickShipment(id))}
              >
                Marquer les lignes préparées
              </button>
            )}
            {target && (
              <button
                className="admin-button primary"
                disabled={busy}
                onClick={() => act(() => advanceShipment(id, target))}
              >
                Passer à : {shipmentLabels[target]}
              </button>
            )}
          </div>
          {error && (
            <p className="command-error" role="alert">
              {error}
            </p>
          )}
          <ShipmentTimeline shipment={s} />
        </>
      )}
    </Drawer>
  );
}

export default function Logistics() {
  const [range, setRange] = useState<Range>(last30Days);
  const [status, setStatus] = useState("PENDING");
  const [selected, setSelected] = useState<number | null>(null);
  const [includeTest, setIncludeTest] = useState(false);
  const overview = useAdminResource(
    () => logisticsOverview(range.from, range.to, includeTest),
    range.from + range.to + includeTest,
    30000,
  );
  const alerts = useAdminResource(
    () => logisticsAlerts(50, includeTest),
    "logistics-alerts-" + includeTest,
    30000,
  );
  const parcels = useAdminResource(
    () => shipmentsInProgress(status, includeTest),
    "parcels-" + status + includeTest,
    15000,
  );
  const o = overview.data;
  const refresh = () => {
    overview.retry();
    alerts.retry();
    parcels.retry();
  };
  return (
    <div className="admin-page">
      <PageHeader
        tag="LOGISTIQUE"
        title="Logistique"
        subtitle="Préparation, expédition et livraison des commandes payées. Indicateurs calculés par le service de stock sur ses colis."
      >
        <label className="admin-toggle">
          <input
            type="checkbox"
            checked={includeTest}
            onChange={(e) => setIncludeTest(e.target.checked)}
          />
          Inclure les entrepôts de test
        </label>
        <DateRange value={range} onChange={setRange} />
        <Refresh onClick={refresh} loading={overview.loading} />
      </PageHeader>
      <ResourceState {...overview} />
      <div
        className="kpi-strip"
        role="group"
        aria-label="Indicateurs logistiques"
      >
        <Kpi
          label="Payées non expédiées"
          value={integer(o?.alerts.paid_not_shipped)}
          note={`Encore à l'entrepôt après ${o?.alerts.threshold_hours ?? 24} h`}
          icon={<TriangleAlert size={16} />}
        />
        <Kpi
          label="Livraisons en retard"
          value={integer(o?.alerts.late_delivery)}
          note="Promesse du transporteur dépassée"
          icon={<TriangleAlert size={16} />}
        />
        <Kpi
          label="Livrées à l'heure"
          value={rate(o?.total.on_time_rate ?? null)}
          note={`${integer(o?.total.delivered)} colis livrés sur la période`}
          icon={<PackageCheck size={16} />}
        />
        <Kpi
          label="Paiement → expédition"
          value={hours(o?.total.ship_hours_p50 ?? null)}
          note={`Médiane · 90 % sous ${hours(o?.total.ship_hours_p90 ?? null)}`}
          icon={<Timer size={16} />}
        />
      </div>
      <Panel
        title="Par entrepôt"
        description="Colis expédiés et livrés sur la période choisie (dates UTC, fin exclue)."
      >
        {o && o.warehouses.length === 0 && <ResourceState empty />}
        {o && o.warehouses.length > 0 && (
          <div className="command-table">
            <table>
              <thead>
                <tr>
                  <th>Entrepôt</th>
                  <th className="numeric">Expédiés</th>
                  <th className="numeric">Paiement → expédition (médiane)</th>
                  <th className="numeric">Livrés</th>
                  <th className="numeric">À l'heure</th>
                  <th className="numeric">2ᵉ tentative</th>
                  <th className="numeric">Retournés</th>
                </tr>
              </thead>
              <tbody>
                {o.warehouses.map((w) => (
                  <tr key={w.warehouse_id}>
                    <td>
                      {w.warehouse_name} <small>{w.warehouse_city}</small>
                    </td>
                    <td className="numeric">{integer(w.shipped)}</td>
                    <td className="numeric">{hours(w.ship_hours_p50)}</td>
                    <td className="numeric">{integer(w.delivered)}</td>
                    <td className="numeric">{rate(w.on_time_rate)}</td>
                    <td className="numeric">{rate(w.second_attempt_rate)}</td>
                    <td className="numeric">{integer(w.returned)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <Panel
        title="Alertes"
        description="Les plus récentes d'abord. Calculées en direct à partir des colis."
      >
        <ResourceState {...alerts} empty={alerts.data?.items.length === 0} />
        {alerts.data && alerts.data.items.length > 0 && (
          <div className="command-table">
            <table>
              <thead>
                <tr>
                  <th>Alerte</th>
                  <th>Colis</th>
                  <th>Commande</th>
                  <th>Entrepôt</th>
                  <th>Statut</th>
                  <th>Depuis</th>
                </tr>
              </thead>
              <tbody>
                {alerts.data.items.map((a) => (
                  <tr key={a.shipment_id}>
                    <td>
                      <Badge
                        value={alertLabels[a.kind]}
                        tone={a.kind === "LATE_DELIVERY" ? "bad" : "warn"}
                      />
                    </td>
                    <td>
                      <button
                        className="row-link"
                        onClick={() => setSelected(a.shipment_id)}
                      >
                        #{a.shipment_id}
                      </button>
                    </td>
                    <td>
                      <Link to={"/admin/orders/" + a.order_id}>
                        #{a.order_id}
                      </Link>
                    </td>
                    <td>{a.warehouse_name}</td>
                    <td>{shipmentLabels[a.status] ?? a.status}</td>
                    <td>{dateTime(a.alert_since)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <Panel
        title="Colis en cours"
        description="Le staff fait avancer un colis ; l'entrepôt et le transporteur simulés aussi, selon leur calendrier."
      >
        <Tabs
          label="Statut des colis"
          value={status}
          onChange={setStatus}
          tabs={OPEN.map((s) => ({
            id: s,
            label: shipmentLabels[s],
            count: o?.open_parcels[s] ?? 0,
          }))}
        />
        <ResourceState {...parcels} empty={parcels.data?.items.length === 0} />
        {parcels.data && parcels.data.items.length > 0 && (
          <div className="command-table">
            <table>
              <thead>
                <tr>
                  <th>Colis</th>
                  <th>Commande</th>
                  <th>Entrepôt</th>
                  <th>Créé</th>
                  <th>Promesse</th>
                </tr>
              </thead>
              <tbody>
                {parcels.data.items.map((s) => (
                  <tr
                    key={s.shipment_id}
                    className={selected === s.shipment_id ? "selected" : ""}
                  >
                    <td>
                      <button
                        className="row-link"
                        onClick={() => setSelected(s.shipment_id)}
                      >
                        #{s.shipment_id}
                      </button>
                    </td>
                    <td>#{s.order_id}</td>
                    <td>{s.warehouse_name}</td>
                    <td>{dateTime(s.created_at)}</td>
                    <td>
                      {s.promised_at ? dateTime(s.promised_at) : "—"}
                      {isLate(s) && <Badge value="En retard" tone="bad" />}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <ReturnsPanel />
      {selected != null && (
        <ParcelInspector
          id={selected}
          onClose={() => setSelected(null)}
          onChanged={refresh}
        />
      )}
    </div>
  );
}
