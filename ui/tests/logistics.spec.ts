import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { parse } from "dotenv";
import { readFileSync, mkdirSync } from "node:fs";
import { resolve } from "node:path";

// Step 7: staff logistics page and customer parcel tracking, on the running platform.
const env = parse(readFileSync(resolve("..", ".env")));
const shots = resolve("..", ".local", "screenshots", "logistics");
test.setTimeout(120000);

async function login(page: Page, who: "ADMIN" | "CUSTOMER", path: string) {
  await page.goto("/login?redirect=" + encodeURIComponent(path));
  await page
    .getByLabel("Identifiant", { exact: true })
    .fill(env[`DEV_${who}_EMAIL`]);
  await page
    .getByLabel("Mot de passe", { exact: true })
    .fill(env[`DEV_${who}_PASSWORD`]);
  await page.getByRole("button", { name: "Se connecter", exact: true }).click();
}

async function checkPage(page: Page, name: string, width: number) {
  mkdirSync(shots, { recursive: true });
  await page.screenshot({
    path: resolve(shots, `${name}-${width}.png`),
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(
    axe.violations.filter((v) =>
      ["critical", "serious"].includes(v.impact || ""),
    ),
  ).toEqual([]);
}

// The administration shell is desktop-only (min. 1280 px, like the other admin specs); the customer page is
// checked on a phone width below.
for (const width of [1440]) {
  test(`staff logistics page: indicators, alerts and a parcel's tracking (${width}px)`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const overview = page.waitForResponse(
      (r) =>
        r.url().includes("/api/inventory/logistics/overview") &&
        r.status() === 200,
    );
    await login(page, "ADMIN", "/admin/logistics");
    const data = await (await overview).json();
    await expect(page.locator(".command-header h1")).toHaveText("Logistique");
    const late = page
      .locator(".kpi-card")
      .filter({ hasText: "Livraisons en retard" })
      .locator(".metric");
    await expect(late).toHaveText(
      data.alerts.late_delivery.toLocaleString("fr-FR"),
    );
    const alertRows = page
      .locator("section")
      .filter({ hasText: "Alertes" })
      .locator("tbody tr");
    if (data.alerts.late_delivery + data.alerts.paid_not_shipped > 0) {
      await expect(alertRows.first()).toBeVisible();
      await alertRows.first().getByRole("button").click();
      const drawer = page.getByRole("dialog");
      await expect(drawer.locator(".shipment-steps li").first()).toBeVisible();
      await page.getByRole("button", { name: "Fermer le détail" }).click();
    }
    await checkPage(page, "admin-logistics", width);
    expect(errors).toEqual([]);
  });
}

test("customer order page shows the recorded tracking of its parcel", async ({
  page,
  request,
}) => {
  const token = (
    await (
      await request.post("/api/auth/login", {
        data: {
          username: env.DEV_CUSTOMER_EMAIL,
          password: env.DEV_CUSTOMER_PASSWORD,
        },
      })
    ).json()
  ).access_token;
  const orders = await (
    await request.get("/api/orders?page=1&page_size=20", {
      headers: { Authorization: "Bearer " + token },
    })
  ).json();
  const shipped = orders.items.find((o: { status: string }) =>
    ["PAID", "SHIPPED", "DELIVERED"].includes(o.status),
  );
  test.skip(!shipped, "no paid order for the development customer yet");
  await page.setViewportSize({ width: 390, height: 900 });
  await login(page, "CUSTOMER", "/account/orders/" + shipped.order_id);
  await expect(
    page.getByRole("heading", { name: "Suivi de livraison" }),
  ).toBeVisible();
  const parcel = page.locator(".shipment").first();
  await expect(parcel).toBeVisible({ timeout: 30000 });
  await expect(parcel.locator(".shipment-steps li").first()).toContainText(
    "Commande payée",
  );
  await checkPage(page, "customer-tracking", 390);
});
