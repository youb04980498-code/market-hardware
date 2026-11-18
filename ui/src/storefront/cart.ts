// Adapted from ecommerce-react stores/cart.ts: persisted Zustand cart. Demo coupons/shipping removed.
import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { Product, ProductImage } from "../types";
import { track } from "../shared/clickstream";
import { publishedImage } from "../shared/productImage";
export interface CartItem {
  productId: string;
  name: string;
  category: string;
  priceCents: number;
  image?: ProductImage;
  quantity: number;
}
interface Cart {
  items: CartItem[];
  add: (p: Product) => void;
  setQty: (id: string, n: number) => void;
  remove: (id: string) => void;
  clear: () => void;
}
export const estimate = (items: CartItem[]) =>
  items.reduce((sum, i) => sum + i.priceCents * i.quantity, 0);
export const useCart = create<Cart>()(
  persist(
    (set) => ({
      items: [],
      add: (p) =>
        set((s) => {
          track("cart_add", {
            product_id: Number(p.productId),
            quantity: 1,
            unit_price_cents: p.priceCents,
          });
          const exists = s.items.some((i) => i.productId === p.productId);
          return {
            items: exists
              ? s.items.map((i) =>
                  i.productId === p.productId
                    ? { ...i, quantity: Math.min(99, i.quantity + 1) }
                    : i,
                )
              : [
                  ...s.items,
                  {
                    productId: p.productId,
                    name: p.name,
                    category: p.category,
                    priceCents: p.priceCents,
                    image: publishedImage(p.images),
                    quantity: 1,
                  },
                ],
          };
        }),
      setQty: (id, n) =>
        set((s) => {
          const line = s.items.find((i) => i.productId === id);
          const next = Math.max(1, Math.min(99, Math.trunc(n) || 1));
          if (line && next !== line.quantity)
            track(next > line.quantity ? "cart_add" : "cart_remove", {
              product_id: Number(id),
              quantity: Math.abs(next - line.quantity),
              unit_price_cents: line.priceCents,
            });
          return {
            items: s.items.map((i) =>
              i.productId === id
                ? {
                    ...i,
                    quantity: Math.max(1, Math.min(99, Math.trunc(n) || 1)),
                  }
                : i,
            ),
          };
        }),
      remove: (id) =>
        set((s) => {
          const line = s.items.find((i) => i.productId === id);
          if (line)
            track("cart_remove", {
              product_id: Number(id),
              quantity: line.quantity,
              unit_price_cents: line.priceCents,
            });
          return { items: s.items.filter((i) => i.productId !== id) };
        }),
      clear: () => set({ items: [] }),
    }),
    { name: "market-cart-v1" },
  ),
);
