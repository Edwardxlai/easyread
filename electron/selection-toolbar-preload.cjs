const {ipcRenderer} = require("electron");
window.addEventListener("DOMContentLoaded", () => {
  const bar = document.getElementById("selbar");
  let token;
  ipcRenderer.on("easyread:toolbar-paint", (_event, model) => {
    token = model.token;
    const root = document.documentElement;
    root.dataset.theme = model.theme;
    root.lang = /^[a-z]{2,3}(-[a-z]{2,8})?$/i.test(model.lang) ? model.lang : "en";
    root.dir = model.dir === "rtl" ? "rtl" : "ltr";
    bar.innerHTML = model.html;
  });
  bar.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (event.isTrusted && button) ipcRenderer.send("easyread:toolbar-pick", token, [...bar.querySelectorAll("button")].indexOf(button));
  });
});
