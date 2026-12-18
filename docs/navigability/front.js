// The front page (index.html): the language buttons. The words are in the page, in both languages (style.css shows one).
import { pickLanguage, saveLanguage } from "./i18n.js";

function setLanguage(lang) {
  document.documentElement.lang = lang;
  document.querySelectorAll(".lang button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === lang)));
}

setLanguage(pickLanguage());
document.querySelectorAll(".lang button").forEach((b) => b.addEventListener("click", () => {
  setLanguage(b.dataset.lang);
  saveLanguage(b.dataset.lang);
}));
