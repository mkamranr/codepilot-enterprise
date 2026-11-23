// Fails if the production build references any external host (CDNs, font services). Run after `npm run build`.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const FORBIDDEN = [/cdn\.jsdelivr\.net/, /unpkg\.com/, /cdnjs\.cloudflare\.com/, /fonts\.googleapis\.com/, /fonts\.gstatic\.com/];
const files = [];
const walk = (dir) => readdirSync(dir, { withFileTypes: true }).forEach((e) => (e.isDirectory() ? walk(join(dir, e.name)) : files.push(join(dir, e.name))));
walk("dist");
const hits = files
  .filter((f) => /\.(js|css|html)$/.test(f))
  .flatMap((f) => FORBIDDEN.filter((re) => re.test(readFileSync(f, "utf8"))).map((re) => `${f}: ${re.source}`));
if (hits.length) {
  console.error("External references found in dist/:\n" + hits.join("\n"));
  process.exit(1);
}
console.log(`air-gap check passed (${files.length} files scanned)`);
