// Talking to GENESIS.
//
// Every request is signed with a key this browser makes when someone signs in. The key
// can be used here but never read or copied, not even by this page, so a stolen sign-in
// is useless anywhere else. The server's half is in app/core/security.py.

const ALGORITHM = { name: "ECDSA", namedCurve: "P-256" };
let keys = null;

// --- Where the key is kept between visits --------------------------------------------
function store(mode, action) {
  return new Promise((resolve, reject) => {
    const opening = indexedDB.open("genesis", 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore("keys");
    opening.onerror = () => reject(opening.error);
    opening.onsuccess = () => {
      const request = action(opening.result.transaction("keys", mode).objectStore("keys"));
      request.onsuccess = () => { opening.result.close(); resolve(request.result); };
      request.onerror = () => reject(request.error);
    };
  });
}

const newKeys = () => crypto.subtle.generateKey(ALGORITHM, false, ["sign"]);

/** The key from an earlier visit. Without one, nobody can be signed in here. */
export async function savedKeys() {
  keys ??= await store("readonly", (s) => s.get("sign-in")).catch(() => null);
  return keys;
}

// --- Signing one request -------------------------------------------------------------
const base64url = (bytes) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const encode = (value) => base64url(new TextEncoder().encode(JSON.stringify(value)));

async function sign(method, url) {
  const { privateKey, publicKey } = (await savedKeys()) ?? (keys = await newKeys());
  const { kty, crv, x, y } = await crypto.subtle.exportKey("jwk", publicKey);
  const header = encode({ typ: "dpop+jwt", alg: "ES256", jwk: { kty, crv, x, y } });
  const claims = encode({ htm: method, htu: url.origin + url.pathname, iat: Math.floor(Date.now() / 1000), jti: crypto.randomUUID() });
  const signature = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, privateKey, new TextEncoder().encode(`${header}.${claims}`));
  return `${header}.${claims}.${base64url(signature)}`;
}

// --- Requests ------------------------------------------------------------------------
export class Refusal extends Error {
  constructor(message, status, stoppedAt) {
    super(message);
    this.status = status;
    this.stoppedAt = stoppedAt;
  }
}

async function send(method, path, body) {
  const url = new URL(path, location.origin);
  const headers = { DPoP: await sign(method, url) };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let reply;
  try {
    reply = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new Refusal("GENESIS can't be reached. Check that it is running, then try again.", 0);
  }
  if (reply.ok) return reply;
  const problem = await reply.json().catch(() => ({}));
  if (reply.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("signed-out"));
  throw new Refusal(problem.detail || "Something went wrong. Please try again.", reply.status, problem.stopped_at);
}

export const get = async (path) => (await send("GET", path)).json();
export const post = async (path, body = {}) => (await send("POST", path, body)).json();

export async function signIn(email, password) {
  keys = await newKeys();
  // Some private windows have no storage. Then the sign-in lasts until the page is closed.
  await store("readwrite", (s) => s.put(keys, "sign-in")).catch(() => {});
  return post("/auth/login", { email, password });
}

export async function signOut() {
  await post("/auth/logout").catch(() => {});
  keys = null;
  await store("readwrite", (s) => s.delete("sign-in")).catch(() => {});
}

export async function download(path, filename) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await (await send("GET", path)).blob());
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
}
