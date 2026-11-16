import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { parse } from "dotenv";
import { readFileSync, mkdirSync } from "node:fs";
import { resolve } from "node:path";

// Step 8: the storefront sends its clickstream; staff see the funnel and abandoned carts.
const env = parse(readFileSync(resolve("..", ".env")));
const shots = resolve("..", ".local", "screenshots", "clickstream");
test.setTimeout(120000);

test("a product view and an add to cart are sent to the clickstream", async ({
  page,
}) => {
  const sent = page.waitForRequest(
    (r) => r.url().includes("/api/analytics/events") && r.method() === "POST",
    { timeout: 20000 },
  );
  await page.goto("/products/1001");
  await page
    .getByRole("button", { name: /Ajouter au panier/i })
    .first()
    .click();
  const body = (await sent).postDataJSON();
  const kinds = body.events.map((e: { event_type: string }) => e.event_type);
  expect(kinds).toEqual(expect.arrayContaining(["product_view", "cart_add"]));
  for (const e of body.events) {
    expect(Object.keys(e)).not.toContain("email");
    expect(e.session_id).toBe(body.events[0].session_id);
  }
  const answer = await (await sent).response();
  expect(answer?.status()).toBe(202);
});

test("staff analytics page shows the shopping funnel and abandoned carts", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const funnel = page.waitForResponse(
    (r) => r.url().includes("/api/analytics/clickstream") && r.status() === 200,
  );
  await page.goto("/login?redirect=" + encodeURIComponent("/admin/analytics"));
  await page
    .getByLabel("Identifiant", { exact: true })
    .fill(env.DEV_ADMIN_EMAIL);
  await page
    .getByLabel("Mot de passe", { exact: true })
    .fill(env.DEV_ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Se connecter", exact: true }).click();
  const data = await (await funnel).json();
  const panel = page
    .locator("section")
    .filter({ hasText: "Parcours d'achat et paniers abandonnés" });
  await expect(panel).toBeVisible();
  await expect(
    panel
      .locator(".kpi-card")
      .filter({ hasText: "Paniers abandonnés" })
      .locator(".metric"),
  ).toHaveText(data.total.abandoned_carts.toLocaleString("fr-FR"));
  mkdirSync(shots, { recursive: true });
  await panel.screenshot({ path: resolve(shots, "admin-funnel-1440.png") });
  const axe = await new AxeBuilder({ page })
    .include("section")
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(
    axe.violations.filter((v) =>
      ["critical", "serious"].includes(v.impact || ""),
    ),
  ).toEqual([]);
});
