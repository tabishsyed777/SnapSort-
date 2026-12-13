import {
  createHash,
  createHmac,
  randomBytes,
  timingSafeEqual,
  createPrivateKey,
  sign,
} from "node:crypto";
import { razorpay } from "./razorpay.mjs";

const hash = (value) => createHash("sha256").update(value).digest("hex");
const mac = (secret, value) =>
  createHmac("sha256", secret).update(value).digest("hex");
const matches = (a, b) =>
  typeof a === "string" &&
  timingSafeEqual(Buffer.from(hash(a)), Buffer.from(hash(b)));
const reply = (value, status = 200) =>
  Response.json(value, { status, headers: { "Cache-Control": "no-store" } });
const fail = (status, message) => reply({ error: message }, status);
const stmt = (env, sql, ...args) => env.DB.prepare(sql).bind(...args);
function setting(value, fallback) {
  const n = Number(value ?? fallback);
  if (!Number.isSafeInteger(n) || n < 1) throw Error("Invalid configuration");
  return n;
}
const licenseKey = (env, seed) =>
  "SS-" + mac(env.LICENSE_SECRET, "license/" + seed);
async function deliver(env, row, provider, recovery = false) {
  if (row.state !== "active" || (row.delivered && !recovery)) return;
  if (!provider.deliver && env.EMAIL_ENABLED !== "true") return; // Owner can enable and replay.
  const key = licenseKey(env, row.seed);
  if (provider.deliver) await provider.deliver(row.email, key);
  else {
    const response = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: {
        authorization: "Bearer " + env.MAIL_API_KEY,
        "content-type": "application/json",
        "Idempotency-Key": recovery
          ? "recovery-" + randomBytes(16).toString("hex")
          : "license-" + row.seed,
      },
      body: JSON.stringify({
        from: env.MAIL_FROM,
        to: [row.email],
        subject: "Your SnapSort Pro license",
        text:
          "Open SnapSort, choose Activate Pro, and enter this key:\n\n" + key,
      }),
    });
    if (!response.ok) throw Error("Delivery pending");
  }
  await stmt(
    env,
    "UPDATE licenses SET delivered=1 WHERE reference=?",
    row.reference,
  ).run();
}
async function receive(env, provider, event) {
  const kind = event.event,
    p = event.payload;
  if (!env.ACCOUNT_ID || event.account_id !== env.ACCOUNT_ID)
    throw Error("Wrong account");
  if (
    kind === "refund.processed" ||
    ["payment.dispute.created", "payment.dispute.lost"].includes(kind)
  ) {
    const id = (p.refund ?? p.dispute)?.entity?.payment_id;
    if (!id) throw Error("Missing payment");
    const reason = kind === "refund.processed" ? "refunded" : "revoked";
    await stmt(
      env,
      "INSERT INTO pro_blocks VALUES(?,?) ON CONFLICT(payment) DO UPDATE SET reason=excluded.reason WHERE excluded.reason='refunded'",
      id,
      reason,
    ).run();
    return;
  }
  if (kind === "payment_link.expired" || kind === "payment_link.cancelled") {
    const link = p.payment_link.entity;
    await stmt(
      env,
      "UPDATE pro_checkouts SET checkout_state=? WHERE reference=? AND link=?",
      kind.split(".")[1],
      link.reference_id,
      link.id,
    ).run();
    return;
  }
  if (kind !== "payment_link.paid") return;
  const link = p.payment_link.entity,
    pay = p.payment.entity;
  const email = link.customer?.email || pay.email;
  const checkout = await stmt(
    env,
    "SELECT * FROM pro_checkouts WHERE reference=? AND link=?",
    link.reference_id,
    link.id,
  ).first();
  if (
    !checkout ||
    link.status !== "paid" ||
    pay.status !== "captured" ||
    pay.currency !== "USD" ||
    link.currency !== "USD" ||
    pay.amount !== checkout.cents ||
    link.amount_paid !== checkout.cents ||
    !pay.id ||
    !pay.order_id ||
    !/^\S+@\S+\.\S+$/.test(email || "")
  )
    throw Error("Unreconciled");
  if (!env.LICENSE_SECRET || env.LICENSE_SECRET.length < 32)
    throw Error("License configuration");
  const seed = randomBytes(32).toString("hex");
  await stmt(
    env,
    "INSERT INTO licenses(reference,payment,order_id,customer,email,seed,lookup) VALUES(?,?,?,?,?,?,?) ON CONFLICT(reference) DO NOTHING",
    checkout.reference,
    pay.id,
    pay.order_id,
    pay.customer_id ?? link.customer?.id ?? null,
    email,
    seed,
    hash(licenseKey(env, seed)),
  ).run();
  const row = await stmt(
    env,
    "SELECT p.*,l.seed FROM pro_purchases p JOIN licenses l USING(reference) WHERE p.reference=? AND p.payment=?",
    checkout.reference,
    pay.id,
  ).first();
  if (!row) throw Error("Conflicting payment");
  await deliver(env, row, provider);
}
async function limitedBody(req, max) {
  if (Number(req.headers.get("content-length")) > max) return null;
  const reader = req.body?.getReader(),
    parts = [];
  let size = 0;
  if (reader) {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > max) {
        await reader.cancel();
        return null;
      }
      parts.push(value);
    }
  }
  return Buffer.concat(parts);
}
async function webhook(req, env, provider) {
  const bytes = await limitedBody(req, 262144);
  if (!bytes) return fail(413, "Payload too large");
  if (
    !env.WEBHOOK_SECRET ||
    !matches(
      req.headers.get("x-razorpay-signature"),
      mac(env.WEBHOOK_SECRET, bytes),
    )
  )
    return fail(403, "Invalid signature");
  const digest = hash(bytes);
  const event = JSON.parse(bytes);
  const providerId =
    req.headers.get("x-razorpay-event-id")?.slice(0, 100) ?? null;
  const reference = event.payload?.payment_link?.entity?.reference_id ?? null;
  const record = (result) =>
    stmt(
      env,
      "INSERT INTO pro_events VALUES(?,?,?,?,?,unixepoch()) ON CONFLICT(digest) DO UPDATE SET result=excluded.result,updated=unixepoch()",
      digest,
      String(event.event).slice(0, 80),
      result,
      providerId,
      reference,
    ).run();
  try {
    await receive(env, provider, event);
    await record("processed");
    return reply({ received: true });
  } catch {
    await record("needs reconciliation");
    return fail(503, "Reconciliation pending");
  }
}
async function deviceAction(env, action, data) {
  if (
    Object.keys(data).sort().join(",") !== "device,key" ||
    typeof data.key !== "string" ||
    data.key.length > 128 ||
    !/^([0-9a-f]{32})$/.test(data.device)
  )
    return fail(400, "Invalid request");
  const license = await stmt(
    env,
    "SELECT reference FROM licenses WHERE lookup=?",
    hash(data.key),
  ).first();
  if (!license) return fail(403, "Invalid license");
  const ref = license.reference,
    device = data.device;
  if (action === "deactivate") {
    await stmt(
      env,
      "DELETE FROM pro_devices WHERE reference=? AND device=?",
      ref,
      device,
    ).run();
    return reply({ state: "Free" });
  }
  const limit = setting(env.DEVICE_LIMIT, 3);
  if (action === "activate") {
    await stmt(
      env,
      `INSERT OR IGNORE INTO pro_devices SELECT reference,? FROM pro_purchases
    WHERE reference=? AND state='active' AND devices<?`,
      device,
      ref,
      limit,
    ).run();
  }
  const row = await stmt(
    env,
    `SELECT state,devices,EXISTS(SELECT 1 FROM pro_devices WHERE reference=? AND device=?) AS allocated
   FROM pro_purchases WHERE reference=?`,
    ref,
    device,
    ref,
  ).first();
  if (row.state !== "active") return fail(403, row.state);
  if (!row.allocated)
    return fail(
      action === "activate" ? 409 : 403,
      action === "activate" ? "Device limit reached" : "Device removed",
    );
  const now = Math.floor(Date.now() / 1000);
  const claims = Buffer.from(
    JSON.stringify({
      product: "snapsort-pro-lifetime",
      device,
      devices: row.devices,
      limit,
      iat: now,
      exp: now + 86400 * setting(env.GRACE_DAYS, 30),
    }),
  );
  const privateKey = createPrivateKey({
    key: Buffer.from(env.SIGNING_PKCS8, "base64"),
    format: "der",
    type: "pkcs8",
  });
  return reply({
    entitlement:
      claims.toString("base64") +
      "." +
      sign(null, claims, privateKey).toString("base64"),
  });
}
const christmasPriceCents = 1000; // USD, one-time purchase
export async function handle(req, env, provider = razorpay) {
  try {
    const url = new URL(req.url),
      action = url.pathname.split("/").pop();
    const ended = Date.now() >= Date.parse("2026-12-26T00:00:00+05:30");
    if (action === "checkout" && ended) return fail(410,"Christmas offer ended");
    const modeEnabled = ["test", "live"].includes(env.PAYMENT_MODE);
    if (action === "checkout" && !modeEnabled) return fail(503,"Checkout unavailable");
    if (action === "offer" && req.method === "GET")
      return reply({
        cents: christmasPriceCents,
        devices: setting(env.DEVICE_LIMIT, 3),
        test: env.PAYMENT_MODE === "test",
        ended, available: !ended && modeEnabled,
      });
    if (action === "status" && req.method === "GET") {
      const row = await stmt(
        env,
        "SELECT state FROM pro_purchases WHERE reference=?",
        url.searchParams.get("reference") ?? "",
      ).first();
      return row ? reply(row) : fail(404, "Unknown checkout");
    }
    if (req.method !== "POST") return fail(405, "POST required");
    if (action === "webhook") return await webhook(req, env, provider);
    if (!req.headers.get("content-type")?.startsWith("application/json"))
      return fail(415, "JSON required");
    const raw = await limitedBody(req, 1024);
    if (!raw) return fail(413, "Request too large");
    const data = JSON.parse(raw.toString());
    if (!data || typeof data !== "object" || Array.isArray(data))
      return fail(400, "Invalid request");
    if (action === "owner") {
      if (
        !env.OWNER_TOKEN ||
        env.OWNER_TOKEN.length < 32 ||
        !matches(req.headers.get("authorization"), "Bearer " + env.OWNER_TOKEN)
      )
        return fail(403, "Unauthorized");
      if (data.action === "inspect") {
        const page = Number(data.page ?? 0);
        if (!Number.isSafeInteger(page) || page < 0)
          return fail(400, "Invalid page");
        const purchases = await stmt(
          env,
          "SELECT * FROM pro_purchases ORDER BY created DESC,reference LIMIT 100 OFFSET ?",
          page * 100,
        ).all();
        const events = await stmt(
          env,
          "SELECT * FROM pro_events ORDER BY updated DESC,digest LIMIT 100 OFFSET ?",
          page * 100,
        ).all();
        return reply({ purchases: purchases.results, events: events.results });
      }
      const row = await stmt(
        env,
        "SELECT p.*,l.seed FROM pro_purchases p JOIN licenses l USING(reference) WHERE p.reference=?",
        data.reference ?? "",
      ).first();
      if (!row) return fail(404, "Unknown purchase");
      if (data.action === "recover") {
        if (row.state !== "active") return fail(409, "License inactive");
        if (!provider.deliver && env.EMAIL_ENABLED !== "true")
          return fail(503, "Mail unavailable");
        await deliver(env, row, provider, true);
      } else if (data.action === "revoke") {
        await stmt(
          env,
          "INSERT OR IGNORE INTO pro_blocks VALUES(?,'revoked')",
          row.payment,
        ).run();
      } else if (data.action === "devices") {
        return reply(
          (
            await stmt(
              env,
              "SELECT device FROM pro_devices WHERE reference=?",
              row.reference,
            ).all()
          ).results,
        );
      } else if (data.action === "remove-device") {
        await stmt(
          env,
          "DELETE FROM pro_devices WHERE reference=? AND device=?",
          row.reference,
          data.device ?? "",
        ).run();
      } else return fail(400, "Unknown owner operation");
      return reply({ ok: true });
    }
    if (action === "checkout") {
      if (
        req.headers.get("origin") !== url.origin ||
        Object.keys(data).join(",") !== "email" ||
        typeof data.email !== "string" ||
        data.email.length > 254 ||
        !/^\S+@\S+\.\S+$/.test(data.email)
      )
        return fail(400, "Enter your purchase email");
      const reference = randomBytes(18).toString("hex"),
        cents = christmasPriceCents;
      if (provider === razorpay) {
        if (
          !env.WEBHOOK_SECRET ||
          !env.ACCOUNT_ID ||
          !(env.LICENSE_SECRET?.length >= 32) ||
          !(env.OWNER_TOKEN?.length >= 32)
        )
          return fail(503, "Checkout not configured");
        const signingKey = createPrivateKey({
          key: Buffer.from(env.SIGNING_PKCS8, "base64"),
          format: "der",
          type: "pkcs8",
        });
        if (signingKey.asymmetricKeyType !== "ed25519")
          return fail(503, "Invalid signing configuration");
        if (
          env.PAYMENT_MODE === "live" &&
          (env.EMAIL_ENABLED !== "true" || !env.MAIL_API_KEY || !env.MAIL_FROM)
        )
          return fail(503, "Delivery unavailable");
      }
      const session = await provider.checkout(
        env,
        reference,
        cents,
        data.email,
      );
      await stmt(
        env,
        "INSERT INTO pro_checkouts(reference,link,cents,product) VALUES(?,?,?,?)",
        reference,
        session.id,
        cents,
        "snapsort-pro-lifetime",
      ).run();
      return reply({ reference, url: session.url });
    }
    if (["activate", "refresh", "deactivate"].includes(action))
      return await deviceAction(env, action, data);
    return fail(404, "Unknown action");
  } catch (e) {
    return fail(e instanceof SyntaxError ? 400 : 503, "Request unavailable");
  }
}
