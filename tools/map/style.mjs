// Стиль карты Protomaps для приложения: светлый, подписи на иврите.
// Шрифты — с OpenFreeMap (в них есть иврит), источник — наш файл карты Израиля в выпуске «map».
import { layers, namedFlavor } from "@protomaps/basemaps";
import { writeFileSync } from "fs";

const URL = "pmtiles://https://github.com/vladico55-svg/homebus-data/releases/download/map/israel.pmtiles";
const ls = layers("protomaps", namedFlavor("light"), { lang: "he" });
for (const l of ls) {
  if (l.layout && l.layout["text-font"]) {
    const f = JSON.stringify(l.layout["text-font"]);
    l.layout["text-font"] = [/Bold|Medium/.test(f) ? "Noto Sans Bold" : /Italic/.test(f) ? "Noto Sans Italic" : "Noto Sans Regular"];
  }
}
const style = {
  version: 8,
  name: "HomeBus light",
  glyphs: "https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf",
  sprite: "https://protomaps.github.io/basemaps-assets/sprites/v4/light",
  sources: {
    protomaps: { type: "vector", url: URL, attribution: "© OpenStreetMap, Protomaps" }
  },
  layers: ls
};
writeFileSync(process.argv[2] || "style-light.json", JSON.stringify(style));
console.log("layers:", ls.length);
