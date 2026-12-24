// Copies dist/spotify-rj.js into Spicetify's Extensions folder.
//
//   node scripts/deploy.mjs           -> copy only
//   node scripts/deploy.mjs --apply   -> copy, register the extension and run `spicetify apply`
//
// Works from Windows (uses %APPDATA%) and from WSL (asks Windows for %APPDATA%
// and converts it with `wslpath`). Override with SPICETIFY_EXTENSIONS_DIR.
import { execSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";

const FILE = "spotify-rj.js";
const isWsl = process.platform === "linux" && !!process.env.WSL_DISTRO_NAME;

function extensionsDir() {
  if (process.env.SPICETIFY_EXTENSIONS_DIR) return process.env.SPICETIFY_EXTENSIONS_DIR;
  if (process.platform === "win32") return join(process.env.APPDATA, "spicetify", "Extensions");
  if (isWsl) {
    const appData = execSync('cmd.exe /c "echo %APPDATA%"', { stdio: ["ignore", "pipe", "ignore"] }).toString().trim();
    return join(execSync(`wslpath -u '${appData}'`).toString().trim(), "spicetify", "Extensions");
  }
  // Linux / macOS default locations
  return join(process.env.HOME, ".config", "spicetify", "Extensions");
}

function spicetify(args) {
  // From WSL, call the Windows spicetify.exe through cmd.exe.
  const cmd = isWsl ? `cmd.exe /c "spicetify ${args}"` : `spicetify ${args}`;
  console.log(`> spicetify ${args}`);
  execSync(cmd, { stdio: "inherit" });
}

const src = join("dist", FILE);
if (!existsSync(src)) {
  console.error(`${src} not found - run "npm run build" first.`);
  process.exit(1);
}
const dir = extensionsDir();
mkdirSync(dir, { recursive: true });
copyFileSync(src, join(dir, FILE));
console.log(`Copied ${src} -> ${join(dir, FILE)}`);

if (process.argv.includes("--apply")) {
  spicetify(`config extensions ${FILE}`); // idempotent: Spicetify ignores duplicates
  spicetify("apply");
} else {
  console.log(`Next (first time only): spicetify config extensions ${FILE}  &&  spicetify apply`);
  console.log("Later updates: just run `spicetify apply` (or reload Spotify with Ctrl+Shift+R if DevTools are enabled).");
}
