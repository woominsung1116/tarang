// 차량 화면용 지도 스타일(ARCHITECTURE.md 8.1): 옅은 회색 땅, 넓은 흰 도로, 회색 건물 덩어리, 적고 큰 라벨.
// Protomaps 기본 지도 타일 형식(v4) 위에 레이어를 직접 쓴다. 의존성 없음(Node 18+).
// 사용: node gen_style.mjs ../../app/src/main/assets/map/style.json
// 소스 URL은 자리표시다. 앱이 실행 중에 내장 지도·서버 지도 주소로 바꾼다(ui/map/MapTiles).
import { writeFileSync } from "node:fs";

const C = {
  land: "#EEF0F3",
  green: "#E0EEDA",
  water: "#D5E1EB",
  building: "#DADDE2",
  buildingLine: "#CDD1D7",
  road: "#FFFFFF",
  casing: "#D0D4DA",
  label: "#31383F",
  halo: "#FFFFFF",
};
const SRC = "base";
const NAME = ["coalesce", ["get", "name"], ["get", "name:ko"]];
const isGil = ["in", "번길", ["coalesce", ["get", "name"], ""]];
const exp = (stops) => ["interpolate", ["exponential", 1.5], ["zoom"], ...stops.flat()];
const plus = (stops, d) => stops.map(([z, w]) => [z, z >= 14 ? w + d : w + d / 2]);

// 도로 면 폭(px, 160dpi에서 1dp = 1px). 줌 16~17에서 큰길 15~20, 골목 7~10.
const MAJOR = [[8, 0.8], [10, 1.5], [12, 3], [14, 7], [15, 10], [16, 15], [17, 20], [18, 32]];
const MINOR = [[12, 0.5], [13, 1], [14, 2.5], [15, 4.5], [16, 7], [17, 10], [18, 16]];
const SERVICE = [[15, 2], [16, 4], [17, 6], [18, 10]];

const majorF = ["in", ["get", "kind"], ["literal", ["highway", "major_road"]]];
const minorF = ["all", ["in", ["get", "kind"], ["literal", ["minor_road", "other"]]], ["!=", ["get", "kind_detail"], "service"]];
const serviceF = ["all", ["==", ["get", "kind"], "minor_road"], ["==", ["get", "kind_detail"], "service"]];
const notTunnel = ["!", ["to-boolean", ["get", "is_tunnel"]]];

const line = (id, filter, color, stops, minzoom, extra = {}) => ({
  id, type: "line", source: SRC, "source-layer": "roads", minzoom,
  filter: ["all", filter, notTunnel],
  layout: { "line-cap": "round", "line-join": "round" },
  paint: { "line-color": color, "line-width": exp(stops), ...extra },
});

const text = (id, sourceLayer, filter, size, minzoom, placement, extra = {}) => ({
  id, type: "symbol", source: SRC, "source-layer": sourceLayer, minzoom, filter,
  layout: {
    "text-field": NAME,
    "text-font": ["Noto Sans Medium"],
    "text-size": size,
    "symbol-placement": placement,
    "text-padding": 12,
    // 동 이름은 기울인 주행 화면에서도 화면 크기 그대로 세운다. 길 이름은 도로 위에 눕힌다
    // (화면 기준으로 세우면 세로로 쌓인 한글 도로명이 옆으로 눕는다).
    "text-pitch-alignment": placement === "line" ? "map" : "viewport",
    ...(placement === "line" ? { "symbol-spacing": 600, "text-max-angle": 25 } : { "text-max-width": 8 }),
    ...extra,
  },
  paint: { "text-color": C.label, "text-halo-color": C.halo, "text-halo-width": 2.5, "text-halo-blur": 0.5 },
});

const layers = [
  { id: "background", type: "background", paint: { "background-color": C.land } },
  { id: "landcover", type: "fill", source: SRC, "source-layer": "landcover",
    filter: ["in", ["get", "kind"], ["literal", ["forest", "grassland", "scrub", "farmland"]]],
    paint: { "fill-color": C.green, "fill-opacity": 0.7 } },
  { id: "landuse_green", type: "fill", source: SRC, "source-layer": "landuse",
    filter: ["in", ["get", "kind"], ["literal", ["park", "grass", "forest", "garden", "grassland", "scrub", "wood", "nature_reserve", "pitch", "golf_course", "cemetery", "meadow"]]],
    paint: { "fill-color": C.green } },
  { id: "water", type: "fill", source: SRC, "source-layer": "water",
    filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": C.water } },
  { id: "water_line", type: "line", source: SRC, "source-layer": "water", minzoom: 12,
    filter: ["==", ["geometry-type"], "LineString"],
    paint: { "line-color": C.water, "line-width": exp([[12, 1], [16, 4], [18, 8]]) } },
  { id: "buildings", type: "fill", source: SRC, "source-layer": "buildings", minzoom: 14,
    filter: ["in", ["get", "kind"], ["literal", ["building", "building_part"]]],
    paint: { "fill-color": C.building, "fill-outline-color": C.buildingLine } },
  line("road_service_casing", serviceF, C.casing, plus(SERVICE, 2), 15),
  line("road_minor_casing", minorF, C.casing, plus(MINOR, 3), 13),
  line("road_major_casing", majorF, C.casing, plus(MAJOR, 3), 8),
  line("road_service", serviceF, C.road, SERVICE, 15),
  line("road_minor", minorF, C.road, MINOR, 13),
  line("road_major", majorF, C.road, MAJOR, 8),
  // 라벨. 차량 화면 기준 24 이상. 주행 화면은 label_major_road·label_place만 남긴다(MapStyle.DRIVE_HIDDEN).
  text("label_minor_road", "roads", ["all", minorF, ["!", isGil]], 24, 16, "line"),
  text("label_gil", "roads", ["all", minorF, isGil], 24, 17, "line"),
  text("label_major_road", "roads", ["all", majorF, ["!", isGil]], 26, 13, "line"),
  text("label_campus", "pois", ["in", ["get", "kind"], ["literal", ["university", "college"]]], 24, 15, "point"),
  text("label_place", "places", ["in", ["get", "kind"], ["literal", ["neighbourhood", "macrohood", "locality"]]], 28, 11, "point"),
];

const style = {
  version: 8,
  name: "taraang-car",
  glyphs: "asset://map/fonts/{fontstack}/{range}.pbf",
  sources: { [SRC]: { type: "vector", url: "pmtiles://asset://map/busan.pmtiles", attribution: "© OpenStreetMap" } },
  layers,
};
writeFileSync(process.argv[2], JSON.stringify(style, null, 1));
console.error("layers:", layers.length);
