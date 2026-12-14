/*
 * "Copiar anuncio a SIG": turns the listing page the owner is LOOKING AT into one CSV row
 * for data/listings/manual.csv (columns of manual_template.csv). It runs only when the owner
 * clicks the bookmark, reads only the page already open in his browser (schema.org JSON-LD
 * and the visible title), sends nothing anywhere and copies the row to the clipboard.
 * It never stores the description, photos or a private seller's name/phone.
 * Not a crawler: one click = one page a person opened.
 */
(function (root) {
  "use strict";
  const COLS = ["seen_on", "portal", "url", "listing_id", "type", "operation", "price",
    "admin_fee", "area_built_m2", "area_land_m2", "rooms", "baths", "parking", "estrato",
    "barrio", "municipality", "address", "lat", "lon", "advertiser_company", "available"];
  const TYPES = ["apartamento", "casa", "lote", "local", "oficina", "bodega", "finca",
    "apartaestudio", "edificio", "consultorio", "habitacion"];

  function flat(node, out) {
    if (Array.isArray(node)) { node.forEach((n) => flat(n, out)); return out; }
    if (node && typeof node === "object") {
      out.push(node);
      if (node["@graph"]) flat(node["@graph"], out);
      ["offers", "itemOffered", "mainEntity", "about", "address", "geo", "floorSize"]
        .forEach((k) => { if (node[k]) flat(node[k], out); });
    }
    return out;
  }
  function num(v) {
    if (v == null) return "";
    if (typeof v === "object") v = v.value != null ? v.value : v.price;
    const s = String(v).replace(/[^\d.,]/g, "").replace(/[.,](?=\d{3}(\D|$))/g, "").replace(",", ".");
    return s && !isNaN(Number(s)) ? String(Math.round(Number(s))) : "";
  }
  function csv(v) {
    const s = v == null ? "" : String(v);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }

  function buildRow(jsonLd, page) {
    const nodes = flat(jsonLd, []);
    const pick = (fn) => { for (const n of nodes) { const v = fn(n); if (v != null && v !== "") return v; } return ""; };
    const text = (page.title + " " + (page.h1 || "")).toLowerCase();
    const host = (page.host || "").replace(/^www\./, "");
    const cleanUrl = page.url.split("#")[0].split("?")[0];
    const row = {
      seen_on: page.today,
      portal: host.split(".")[0],
      url: cleanUrl,
      listing_id: (cleanUrl.match(/(\d{6,})(?:\D*$)/) || [])[1] || pick((n) => n.sku || n.productID || n.identifier),
      type: TYPES.find((t) => text.includes(t)) || "",
      operation: /arriendo|alquiler|for rent/.test(text) ? "arriendo" : (/venta|for sale/.test(text) ? "venta" : ""),
      price: num(pick((n) => n.price != null ? n : null)),
      admin_fee: "",
      area_built_m2: num(pick((n) => n.floorSize || (n.unitCode === "MTK" ? n : null))),
      area_land_m2: "",
      rooms: num(pick((n) => n.numberOfRooms != null ? n.numberOfRooms : n.numberOfBedrooms)),
      baths: num(pick((n) => n.numberOfBathroomsTotal != null ? n.numberOfBathroomsTotal : n.numberOfFullBathrooms)),
      parking: "",
      estrato: (text.match(/estrato\s*(\d)/) || [])[1] || "",
      barrio: "", // portals mix barrio and city in addressLocality: the owner fills it
      municipality: pick((n) => n["@type"] === "PostalAddress" ? n.addressLocality || n.addressRegion : null),
      address: pick((n) => n["@type"] === "PostalAddress" ? n.streetAddress : null),
      lat: pick((n) => n.latitude != null ? String(n.latitude) : null),
      lon: pick((n) => n.longitude != null ? String(n.longitude) : null),
      advertiser_company: "", // filled by the owner only when it is a company
      available: "si",
    };
    return COLS.map((c) => csv(row[c])).join(",");
  }

  function run(doc, win) {
    const blocks = [...doc.querySelectorAll('script[type="application/ld+json"]')];
    const data = [];
    blocks.forEach((b) => { try { data.push(JSON.parse(b.textContent)); } catch (e) { /* skip invalid block */ } });
    const today = new Date().toISOString().slice(0, 10);
    const h1 = doc.querySelector("h1");
    const line = buildRow(data, { url: win.location.href, host: win.location.hostname, title: doc.title,
      h1: h1 ? h1.textContent : "", today });
    const done = () => win.prompt("Fila copiada. Revisa y pégala en data/listings/manual.csv:", line);
    if (win.navigator.clipboard) win.navigator.clipboard.writeText(line).then(done, done); else done();
    return line;
  }

  root.SigListingRow = { buildRow, run, COLS };
})(typeof window !== "undefined" ? window : globalThis);
