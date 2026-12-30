import fs from "node:fs";
import { renderArchitectureDiagram } from "../diagrams/DiagramRenderer.js";
const [input, output] = process.argv.slice(2);
if (!input || !output) throw new Error("Usage: diagram-preview.mjs artifact.json preview.svg");
const artifact = JSON.parse(fs.readFileSync(input, "utf8"));
const result = renderArchitectureDiagram(artifact, {idPrefix:"preview", showEdgeLabels:true});
if (!Object.keys(result.layout.nodeBoxes).length || result.mapping.unmapped.length) throw new Error("Diagram could not be rendered completely.");
fs.writeFileSync(output, result.svg, "utf8");
