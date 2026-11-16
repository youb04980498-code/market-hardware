import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { ShipmentTimeline } from "./ShipmentTimeline";
import { isLate, nextStatus, rate, type Shipment } from "./model";

const parcel = (patch: Partial<Shipment> = {}): Shipment => ({
  shipment_id: 42,
  order_id: 7,
  warehouse_id: 102,
  warehouse_name: "Lyon Saint-Exupery",
  warehouse_city: "Lyon",
  carrier_code: "SIM_STANDARD",
  carrier_name: "Transporteur simulé (standard)",
  service_level: "STANDARD",
  status: "IN_TRANSIT",
  tracking_number: "MHS0000000042",
  promised_at: "2099-01-03T10:00:00Z",
  created_at: "2099-01-01T10:00:00Z",
  shipped_at: "2099-01-01T18:00:00Z",
  delivered_at: null,
  delivery_attempts: 0,
  items: [{ product_id: 1001, quantity: 2 }],
  events: [
    {
      status: "PENDING",
      occurred_at: "2099-01-01T10:00:00Z",
      location: "Entrepôt Lyon",
      detail: "",
    },
    {
      status: "SHIPPED",
      occurred_at: "2099-01-01T18:00:00Z",
      location: "Entrepôt Lyon",
      detail: "",
    },
    {
      status: "IN_TRANSIT",
      occurred_at: "2099-01-02T02:00:00Z",
      location: "Plateforme de tri de Lyon",
      detail: "",
    },
  ],
  ...patch,
});

describe("parcel tracking", () => {
  it("shows only the recorded steps, with their places, and the carrier's promise", () => {
    render(<ShipmentTimeline shipment={parcel()} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getByText(/Plateforme de tri de Lyon/)).toBeInTheDocument();
    expect(
      screen.getByText(/Livraison promise par le transporteur/),
    ).toBeInTheDocument();
    expect(screen.queryByText("Livré")).not.toBeInTheDocument();
    expect(screen.queryByText(/En retard/)).not.toBeInTheDocument();
  });

  it("flags a parcel past its promise and never a delivered one", () => {
    const late = parcel({ promised_at: "2000-01-01T00:00:00Z" });
    render(<ShipmentTimeline shipment={late} />);
    expect(screen.getByRole("status")).toHaveTextContent("En retard");
    expect(
      isLate({ status: "DELIVERED", promised_at: "2000-01-01T00:00:00Z" }),
    ).toBe(false);
  });

  it("does not invent a delivery date before the parcel leaves the warehouse", () => {
    render(
      <ShipmentTimeline
        shipment={parcel({
          status: "PICKING",
          promised_at: null,
          tracking_number: null,
        })}
      />,
    );
    expect(
      screen.getByText(/sera connue à la remise au transporteur/),
    ).toBeInTheDocument();
  });

  it("offers the next legal step only", () => {
    expect(nextStatus("PICKING")).toBe("PACKED");
    expect(nextStatus("DELIVERY_FAILED")).toBe("OUT_FOR_DELIVERY");
    expect(nextStatus("DELIVERED")).toBeNull();
    expect(rate(0.875)).toBe("87,5 %");
    expect(rate(null)).toBe("—");
  });
});
