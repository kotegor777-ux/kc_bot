"use strict";

const byId = (id) => document.getElementById(id);
const buttons = [...document.querySelectorAll("[data-action]")];
const states = {
  off: ["Смена закрыта", "start"],
  working: ["Вы на смене", "break", "finish"],
  paused: ["Вы на перерыве", "return"],
};
let connection;
let pending;
let busy = false;

function notice(message) {
  byId("notice").textContent = message;
}

async function request(path, data, config = connection) {
  const headers = data ? {"Content-Type": "application/json"} : {};
  if (config.credential) headers.Authorization = "Bearer " + config.credential;
  const response = await fetch(config.server + "/shift/" + path, {
    method: data ? "POST" : "GET",
    headers,
    body: data ? JSON.stringify(data) : undefined,
    signal: AbortSignal.timeout(8000),
    redirect: "error",
  });
  if (!response.ok) {
    const error = new Error(await response.text());
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function showStatus(status) {
  const [label, ...actions] = states[status];
  byId("status").textContent = label;
  byId("retry").hidden = !pending;
  for (const button of buttons) button.hidden = Boolean(pending) || !actions.includes(button.dataset.action);
}

function showConnectionForm() {
  byId("connect").hidden = false;
  byId("shift").hidden = true;
}

async function refresh() {
  byId("connect").hidden = true;
  byId("shift").hidden = false;
  byId("refresh").hidden = true;
  try {
    const result = await request("status");
    byId("operator").textContent = result.name + " · группа " + result.team;
    showStatus(result.status);
  } catch (error) {
    if (error.status === 401) {
      await chrome.storage.local.remove(["connection", "pending"]);
      connection = pending = undefined;
      showConnectionForm();
      notice("Подключитесь заново по коду.");
    } else {
      byId("refresh").hidden = false;
      notice("Сервис недоступен. Проверьте связь.");
    }
  }
}

async function submitEvent(action) {
  if (busy) return;
  busy = true;
  for (const button of buttons) button.disabled = true;
  byId("retry").disabled = true;
  try {
    pending ||= {id: crypto.randomUUID(), action};
    await chrome.storage.local.set({pending});
    const result = await request("event", pending);
    await chrome.storage.local.remove("pending");
    pending = undefined;
    showStatus(result.status);
    notice("Отметка принята.");
  } catch (error) {
    if (error.status === 401 || error.status === 409) {
      await chrome.storage.local.remove("pending");
      pending = undefined;
      notice(error.status === 409 ? "Обновили статус. Проверьте доступные кнопки." : "");
      await refresh();
    } else {
      for (const button of buttons) button.hidden = true;
      byId("retry").hidden = false;
      notice("Отметка ожидает отправки.");
    }
  } finally {
    busy = false;
    for (const button of buttons) button.disabled = false;
    byId("retry").disabled = false;
  }
}

byId("connect").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy) return;
  busy = true;
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  try {
    const server = new URL(byId("server").value);
    if (server.protocol !== "https:" || server.username || server.password) {
      notice("Укажите адрес сервиса с https.");
      return;
    }
    const allowed = await chrome.permissions.request({origins: [server.origin + "/*"]});
    if (!allowed) {
      notice("Разрешите подключение к адресу сервиса.");
      return;
    }
    const key = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
      .replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
    const saved = (await chrome.storage.local.get("activation")).activation;
    const config = saved?.server === server.origin ? saved : {server: server.origin, credential: key};
    await chrome.storage.local.set({activation: config});
    await request("activate", {code: byId("code").value.trim(), credential: config.credential}, {server: config.server});
    await chrome.storage.local.set({connection: config});
    await chrome.storage.local.remove("activation");
    byId("code").value = "";
    connection = config;
    notice("");
    await refresh();
  } catch (error) {
    notice(error.status === 401 || error.status === 400 ? "Проверьте код подключения." : "Сервис недоступен. Попробуйте ещё раз.");
  } finally {
    busy = false;
    button.disabled = false;
  }
});

for (const button of buttons) button.addEventListener("click", () => submitEvent(button.dataset.action));
byId("retry").addEventListener("click", () => submitEvent());
byId("refresh").addEventListener("click", refresh);
chrome.storage.local.get(["connection", "pending", "activation"]).then(async (saved) => {
  ({connection, pending} = saved);
  if (!connection) {
    byId("server").value = saved.activation?.server || "";
    showConnectionForm();
    return;
  }
  await refresh();
  if (connection && pending) await submitEvent();
});
