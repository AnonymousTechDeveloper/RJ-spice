// Bundles src/app.ts into a single Spicetify extension file: dist/spotify-rj.js
// Usage: node build.mjs [--watch]
import * as esbuild from "esbuild";

const options = {
  entryPoints: ["src/app.ts"],
  outfile: "dist/spotify-rj.js",
  bundle: true,
  format: "iife", // Spicetify loads extensions as plain <script>s
  target: "chrome110", // Spotify desktop embeds a recent Chromium (CEF)
  charset: "utf8",
  legalComments: "none",
  banner: { js: "// SpotifyRJ - AI radio jockey for Spotify (Spicetify extension). Built file - edit src/ instead." },
  logLevel: "info",
};

if (process.argv.includes("--watch")) {
  const ctx = await esbuild.context(options);
  await ctx.watch();
  console.log("Watching src/ for changes... (run `npm run deploy` + `spicetify apply` to load them)");
} else {
  await esbuild.build(options);
}
