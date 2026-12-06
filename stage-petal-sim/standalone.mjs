import { readFile, writeFile, mkdir } from "node:fs/promises";

const read = (name, encoding) => readFile(new URL(name, import.meta.url), encoding);
const [template, css, photo] = await Promise.all([
  read("index.html", "utf8"), read("studio.css", "utf8"), read("arena.webp")
]);
const scriptTag = /\s*<script defer src="([\w.-]+)"><\/script>/g;
const scripts = await Promise.all(Array.from(template.matchAll(scriptTag), match => read(match[1], "utf8")));
// Inline scripts run after the markup; defer only applies to external classic scripts.
const tail = scripts.map(code => "<script>\n" + code.replace(/<\/script/gi, "<\\/script") + "\n</script>").join("\n");
const portable = template
  .replace(scriptTag, "")
  .replace('<link rel="stylesheet" href="studio.css">', () => "<style>\n" + css + "\n</style>")
  .replace('src="arena.webp"', () => 'src="data:image/webp;base64,' + photo.toString("base64") + '"')
  .replace("</body>", () => tail + "\n</body>");

const folder = new URL("../_data/stage-petal-sim/", import.meta.url);
await mkdir(folder, { recursive: true });
await writeFile(new URL("花吹雪.html", folder), portable);
console.log("花吹雪.html  " + (Buffer.byteLength(portable) / 1024).toFixed(0) + " KiB");
