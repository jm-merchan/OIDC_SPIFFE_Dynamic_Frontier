import EN from "./translations.en.json";
import traceEN from "./trace.en.json";

export type Lang = "en" | "es";
export const LANGS: Lang[] = ["en", "es"];


const catalogue: Record<string, string> = { ...EN, ...traceEN };

export function translator(lang: Lang) {
  return (text: string, values: Record<string, unknown> = {}) => {
    const translated = lang === "en" ? catalogue[text] ?? text : text;
    return translated.replace(/\{(\w+)\}/g, (match, key) => (Object.hasOwn(values, key) ? String(values[key]) : match));
  };
}

/** Language of the page being viewed (the build writes <html lang>). Browser only. */
export function pageLang(): Lang {
  return typeof document !== "undefined" && document.documentElement.lang === "en" ? "en" : "es";
}
export const locale = (lang: Lang) => (lang === "en" ? "en-US" : "es-ES");

/** Client-side t() bound to the page language. */
export function t(text: string, values: Record<string, unknown> = {}) {
  return translator(pageLang())(text, values);
}


export const langPaths = () => LANGS.map(lang => ({ params: { lang } }));
