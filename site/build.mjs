// Сборка сайта: public → dist, стили внутрь страниц, плюс библиотеки движения и шрифты из node_modules.
import { cpSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { inlineStyles } from "./tools/inline.mjs";

const out = "dist";
rmSync(out, { recursive: true, force: true });
cpSync("public", out, { recursive: true });
for (const f of readdirSync(`${out}/_l`)) {
  const page = `${out}/_l/${f}`;
  writeFileSync(page, inlineStyles(readFileSync(page, "utf8"), (path) => readFileSync(`${out}${path}`, "utf8")));
}
mkdirSync(`${out}/vendor`, { recursive: true });
mkdirSync(`${out}/fonts`, { recursive: true });
for (const f of ["gsap.min.js", "ScrollTrigger.min.js", "Flip.min.js"]) cpSync(`node_modules/gsap/dist/${f}`, `${out}/vendor/${f}`);
cpSync("node_modules/lenis/dist/lenis.min.js", `${out}/vendor/lenis.min.js`);
for (const pkg of ["onest", "unbounded"]) {
  for (const sub of ["cyrillic-ext", "cyrillic", "latin-ext", "latin"]) {
    const name = `${pkg}-${sub}-wght-normal.woff2`;
    cpSync(`node_modules/@fontsource-variable/${pkg}/files/${name}`, `${out}/fonts/${name}`);
  }
}
console.log("site: dist ready");
