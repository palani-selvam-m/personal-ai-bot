// Makes the installer for one address: npm run build -- https://agent.example.com
import { writeFileSync } from "node:fs";
import path from "node:path";
import { build } from "electron-builder";

const HERE = import.meta.dirname;
const address = process.argv[2] ?? "";
const url = URL.canParse(address) ? new URL(address) : null;
if (url?.protocol !== "https:" || url.pathname !== "/") {
  console.error("Say where the app is: npm run build -- https://agent.example.com");
  process.exit(1);
}
writeFileSync(path.join(HERE, "address.json"), JSON.stringify({ address: url.origin }));

await build({
  projectDir: HERE,
  win: ["nsis"],
  publish: "never",
  config: {
    appId: "work.agent.desktop",
    productName: "Work Agent",
    files: ["*.js", "*.cjs", "*.html", "icon.png", "address.json", "!*.test.js", "!build.js"],
    electronLanguages: ["en-US"],
    win: { icon: "icon.png" },
    // For this user only, so no administrator is needed. It starts by itself when it is done.
    nsis: { oneClick: true, perMachine: false, runAfterFinish: true, artifactName: "Work-Agent-Setup.exe" },
  },
});
