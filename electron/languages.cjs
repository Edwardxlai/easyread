/* The startup window and native dialogs appear before the backend is ready.
   Only explicit UI codes from the shared catalog may select a dictionary. */
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const web = path.join(__dirname, "..", "easyread", "web");
const catalog = require("../easyread/web/languages.json");
const english = require("../easyread/web/i18n/en.json");
const dictionaries = new Map([["en", english]]);

function resolve(tag) {
  if (typeof tag !== "string" || tag.length > 255) return "";
  const id = tag.trim().toLowerCase().split(/[.:@]/)[0].replaceAll("_", "-");
  const parts = id.split("-");
  let base = Object.hasOwn(catalog.aliases, parts[0]) ? catalog.aliases[parts[0]] : parts[0];
  if (base === "zh" && (parts.includes("hant") || id.includes("traditional") ||
      (!parts.includes("hans") && parts.some(p => ["tw","hk","mo"].includes(p))))) base = "zh-Hant";
  // Never select the Gurmukhi dictionary for a request for Shahmukhi.
  if (base === "pa" && (parts.includes("arab") || (parts.includes("pk") && !parts.includes("guru")))) base = "pa-Arab";
  return catalog.ui.find(code => code.toLowerCase() === id) || (catalog.ui.includes(base) ? base : "");
}

function localeFor(app, env = process.env) {
  const forced = resolve(env.EASYREAD_LANG);
  if (forced) return forced;
  const home = env.EASYREAD_HOME || (app.isPackaged ? path.join(os.homedir(), "EasyRead") : path.resolve(__dirname, ".."));
  const prefs = env.EASYREAD_LIBRARY ? path.join(env.EASYREAD_LIBRARY, ".prefs.json") : path.join(home, "prefs.json");
  const locations = [prefs];
  if (!env.EASYREAD_HOME && !env.EASYREAD_LIBRARY && process.platform === "win32" && app.isPackaged) {
    locations.unshift(path.join(path.dirname(process.execPath), "data", "prefs.json"));
  }
  for (const file of locations) {
    try {
      const choice = JSON.parse(fs.readFileSync(file, "utf8"))?.ui?.lang;
      return resolve(choice) || resolve(env.EASYREAD_SYSTEM_LANG || app.getLocale()) || "en";
    } catch { /* The default applies to a fresh installation. */ }
  }
  return resolve(env.EASYREAD_SYSTEM_LANG || app.getLocale()) || "en";
}

function text(tag, key, values = {}) {
  const code = resolve(tag) || "en";
  if (code === "zh") return fill(key, values);
  if (!dictionaries.has(code)) {
    try {
      dictionaries.set(code, JSON.parse(fs.readFileSync(path.join(web, "i18n", code+".json"), "utf8")));
    } catch { dictionaries.set(code, english); }
  }
  return fill(dictionaries.get(code)[key] || english[key] || key, values);
}

function fill(text, values) {
  return text.replace(/\{(\w+)\}/g, (whole, name) => Object.hasOwn(values, name) ? String(values[name]) : whole);
}

module.exports = {localeFor, resolve, text, isRtl: code => catalog.rtl.includes(code)};
