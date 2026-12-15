export interface Product {
  productId: string;
  sku: string;
  name: string;
  description: string;
  brand: string;
  category: string;
  priceCents: number;
  currency: string;
  active: boolean;
  attributes: Record<string, unknown>;
  images?: ProductImage[];
  publicationVersion: number;
  publishedAt: string;
  validationStatus: string;
  sourceSystem: string;
  /** Step 18: top 10 of its category over 30 days, written back by the reverse ETL through the PIM. */
  bestseller?: boolean;
  salesRank?: number | null;
}
export interface ProductImage {
  url: string;
  alt: string;
  width: number | null;
  height: number | null;
}
export interface ProductPage {
  items: Product[];
  total: number;
  page: number;
  pageSize: number;
  hasNext: boolean;
}
export interface User {
  user_id: number;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  roles: string[];
}
export interface Tokens {
  access_token: string;
  refresh_token?: string;
  token_type?: string;
  expires_in: number;
}
export interface OrderLine {
  product_id: number;
  product_name: string | null;
  sku: string | null;
  quantity: number;
  unit_price_cents: number;
  warehouse_id: number | null;
  publication_version: number | null;
}
export interface Order {
  order_id: number;
  status: string;
  total_cents: number;
  discount_cents?: number;
  shipping_cents?: number;
  promo?: OrderPromo | null;
  currency: string;
  created_at: string;
  items: OrderLine[];
  complete: boolean;
  saga: {
    step: string;
    payment_id: number | null;
    failure_code: string | null;
    attempts: number;
    next_attempt_at: string;
  } | null;
}
export interface OrderPage {
  items: Order[];
  total: number;
  page: number;
  page_size: number;
}
export interface Stock {
  product_id: number;
  quantity: number;
  reserved_quantity: number;
  available: number;
}
export interface WarehouseStock extends Stock {
  warehouse_id: number;
  name: string;
  city: string;
}
export interface CartBody {
  items: { product_id: number; quantity: number }[];
  warehouse_id: number;
  promo_code?: string;
}
export interface OrderPromo {
  code: string;
  discount_cents: number;
  status: "ACTIVE" | "RELEASED";
}
export interface ValidatedCart {
  items: OrderLine[];
  subtotal_cents: number;
  discount_cents: number;
  shipping_cents: number;
  shipping_waived_cents: number;
  free_shipping_from_cents: number | null;
  promo_code: string | null;
  total_cents: number;
  currency: string;
  valid: boolean;
  availability: {
    product_id: number;
    available: number;
    sufficient: boolean;
  }[];
}
export interface Invoice {
  invoice_id: number;
  invoice_number: string;
  order_id: number;
  payment_id: number;
  status: "PENDING" | "ISSUED" | "VOID";
  issued_at: string;
  total_cents: number;
  download_path: string | null;
  emailed_at?: string | null;
}
export interface Payment {
  payment_id: number;
  order_id: number;
  amount_cents: number;
  status: string;
  refunds?: { refund_id: string; status: string; amount_cents: number }[];
}
// Step 22: PC Build Solver (POST /api/ai/builds).
export interface BuildItem {
  category: string;
  product_id: number;
  sku: string;
  name: string;
  brand: string;
  quantity: number;
  unit_price_cents: number;
  line_total_cents: number;
  justification: string;
}
export interface CompatibilityCheck {
  rule: string;
  products: number[];
  status: "VALIDATED" | "UNKNOWN" | "FAILED";
  evidence: string;
  proof?: CypherProof | null;
}
export interface BuildAlternative {
  label: string;
  total_cents: number;
  warehouse_id: number;
  performance_score: number;
  cpu: string;
  gpu: string | null;
}
export interface PcBuild {
  build_id: string;
  status: "BUILD" | "no_feasible_build";
  usage: string;
  budget_cents: number;
  total_cents: number | null;
  remaining_cents: number | null;
  warehouse_id: number | null;
  warehouse: string | null;
  performance_score: number | null;
  fully_validated: boolean;
  items: BuildItem[];
  compatibility_checks: CompatibilityCheck[];
  price_checked_at: string;
  stock_checked_at: string;
  warnings: string[];
  alternatives: BuildAlternative[];
  adjustments: string[];
}
export interface BuildRequest {
  budget_cents: number;
  usage: "gaming" | "creation" | "office";
  requirements: { min_ram_gb?: number; min_storage_gb?: number };
  preferences: { cpu_brand?: "AMD" | "Intel" };
}
// Step 22b: conversational assistant (POST /api/ai/chat).
export interface ChatConstraints {
  budget_euros: number | null;
  usage: "gaming" | "creation" | "office" | null;
  min_ram_gb: number | null;
  min_storage_gb: number | null;
  cpu_brand: "AMD" | "Intel" | null;
}
export interface ChatReply {
  status: "BUILD" | "no_feasible_build" | "needs_information" | "COMPATIBILITY";
  compatibility?: CompatibilityAnswer | null;
  reply: string;
  constraints: ChatConstraints;
  constraints_source: "llm" | "rules";
  suggestions: Partial<ChatConstraints>;
  suggestions_source: "llm" | null;
  explanation_source: "llm" | "template" | null;
  model: string;
  llm_seconds: { extract: number; explain: number };
  build: PcBuild | null;
}
// Step 25: compatibility proven by Neo4j (POST /api/ai/compatibility, /api/ai/proofs/verify).
export interface CypherProof {
  cypher: string;
  parameters: { rule: string; from_id: number; to_id: number };
  access_mode: "READ";
  rows?: Record<string, unknown>[];
  executed_at?: string;
  seconds?: number;
}
export interface CompatibilityAnswer {
  status: "VALIDATED" | "NOT_PROVEN" | "NO_DIRECT_RULE" | "UNKNOWN_PRODUCT";
  answer: string;
  rule: string | null;
  products: { product_id: number; name: string; category: string }[];
  proof: CypherProof | null;
}
export interface ProofVerdict {
  matches: boolean;
  rows: Record<string, unknown>[];
  expected_rows: Record<string, unknown>[];
  executed_at: string;
  access_mode: "READ";
}
