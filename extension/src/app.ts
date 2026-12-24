/**
 * SpotifyRJ - Spicetify extension entry point.
 *
 * Waits for the Spicetify APIs to be ready, starts the RJ controller and adds
 * a "Spotify RJ" sub-menu to the profile menu (top-right avatar):
 *
 *   - Enabled                 toggle the RJ on/off
 *   - Talk after this song    force a break at the end of the current song
 *   - Settings…               open the settings popup
 *
 * For debugging, the controller is exposed as `window.SpotifyRJ` in DevTools.
 */

import { RJController } from "./controller";
import { log } from "./log";
import { loadSettings, saveSettings } from "./settings";
import { openSettings } from "./settingsUI";

async function waitForSpicetify(): Promise<void> {
  while (
    typeof Spicetify === "undefined" ||
    !Spicetify.Player?.addEventListener ||
    !Spicetify.Platform ||
    !Spicetify.Menu ||
    !Spicetify.LocalStorage ||
    !Spicetify.PopupModal
  ) {
    await new Promise((r) => setTimeout(r, 300));
  }
}

async function main(): Promise<void> {
  await waitForSpicetify();

  let settings = loadSettings();
  const controller = new RJController(() => settings);

  const enabledItem = new Spicetify.Menu.Item("Enabled", settings.enabled, (self) => {
    settings = { ...settings, enabled: !settings.enabled };
    saveSettings(settings);
    self.setState(settings.enabled);
    controller.settingsChanged();
    Spicetify.showNotification(`RJ ${settings.enabled ? "on" : "off"}`);
  });
  const talkItem = new Spicetify.Menu.Item("Talk after this song", false, () => controller.talkAfterThisSong());
  const settingsItem = new Spicetify.Menu.Item("Settings…", false, () =>
    openSettings(controller, settings, (next) => {
      settings = next;
      enabledItem.setState(settings.enabled);
      controller.settingsChanged();
    }),
  );
  new Spicetify.Menu.SubMenu("Spotify RJ", [enabledItem, talkItem, settingsItem]).register();

  controller.start();
  (window as unknown as { SpotifyRJ: RJController }).SpotifyRJ = controller;
  log.info("loaded", settings);
}

main().catch((err) => log.error("failed to start", err));
