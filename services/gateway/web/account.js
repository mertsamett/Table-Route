"use strict";

const accountDialog = $("#account-dialog");
const accountMenu = $("#account-menu");
const authForm = $("#auth-form");
let authMode, destination;
const sessionChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("tr-session") : null;
sessionChannel?.addEventListener("message", () => location.reload());
window.addEventListener("pageshow", event => {
  if (event.persisted) location.reload();
});

function showAccount(mode = "login", next = "discover") {
  authMode = mode;
  destination = next;
  const register = mode === "register";
  const change = mode === "password";
  $("#account-title").textContent = change ? "Change password" : register ? "Create account" : "Welcome back";
  $("#account-copy").textContent = change ? "Changing your password signs you out on other devices."
    : register ? "Keep your orders together and track every delivery."
    : next === "basket" ? "Sign in to finish your order. Your basket is saved."
    : "Sign in to order and follow your deliveries.";
  $("#password-label").textContent = change ? "New password" : "Password";
  $("#password-hint").hidden = mode === "login";
  $("#password").autocomplete = mode === "login" ? "current-password" : "new-password";
  $("#password").value = "";
  $("#password").type = "password";
  $("#show-password").textContent = "Show";
  $("#show-password").setAttribute("aria-pressed", "false");
  $("#submit-auth").textContent = change ? "Update password" : register ? "Create account" : "Sign in";
  $("#auth-error").hidden = true;
  if (!change) {
    $(".switch-account span").textContent = register ? "Already have an account?" : "New here?";
    $("#switch-auth").textContent = register ? "Sign in" : "Create account";
  }
  if (!accountDialog.open) {
    accountDialog.showModal();
    animateChange(accountDialog, [{opacity: 0, transform: "translateY(16px)"}, {opacity: 1, transform: "none"}], 260);
  }
  (change ? $("#current-password") : $("#username")).focus();
}
$("#sign-in")?.addEventListener("click", () => showAccount());
$("#switch-auth")?.addEventListener("click", () => showAccount(authMode === "login" ? "register" : "login", destination));
$("#change-password")?.addEventListener("click", () => {
  accountMenu.open = false;
  showAccount("password");
});
$("#show-password").addEventListener("click", event => {
  const visible = $("#password").type === "password";
  $("#password").type = visible ? "text" : "password";
  event.currentTarget.textContent = visible ? "Hide" : "Show";
  event.currentTarget.setAttribute("aria-pressed", String(visible));
});
for (const close of document.querySelectorAll("[data-close]"))
  close.addEventListener("click", () => close.closest("dialog").close());
document.addEventListener("click", event => {
  if (accountMenu && !accountMenu.contains(event.target)) accountMenu.open = false;
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && accountMenu?.open) {
    accountMenu.open = false;
    accountMenu.querySelector("summary").focus();
  }
});
accountDialog.addEventListener("close", () => authForm.reset());

function refreshAccount(target) {
  sessionChannel?.postMessage("changed");
  history.replaceState(null, "", "#" + target);
  location.reload();
}

function transferBasket(user) {
  const guest = storage.get("tr-basket", null);
  if (!guest || !Object.keys(guest.cart || {}).length) return;
  const key = "tr-basket:" + user.id;
  const saved = storage.get(key, null);
  const cart = {...saved?.cart};
  for (const [id, count] of Object.entries(guest.cart))
    cart[id] = Math.min(20, count + (cart[id] || 0));
  const kitchens = [...new Set([...(saved?.kitchens || []), ...(guest.kitchens || []), guest.restaurantId])];
  storage.set(key, {...guest, kitchens, cart});
  storage.set("tr-basket", null);
}

authForm.addEventListener("submit", async event => {
  event.preventDefault();
  const submit = $("#submit-auth");
  if (submit.disabled) return;
  const data = {password: $("#password").value};
  if (authMode === "password") data.current = $("#current-password").value;
  else data.username = $("#username").value.trim();
  const mode = authMode;
  submit.disabled = true;
  submit.setAttribute("aria-busy", "true");
  if ($("#switch-auth")) $("#switch-auth").disabled = true;
  $("#auth-error").hidden = true;
  try {
    const {user} = await api("/api/auth/" + mode, "POST", data);
    if (mode === "password") {
      accountDialog.close();
      toast("Your password has been updated.");
      sessionChannel?.postMessage("changed");
      return;
    }
    if (user.role === "customer") transferBasket(user);
    refreshAccount(user.role === "platform" ? "platform" : user.role === "admin" ? "tracking" : destination);
  } catch (error) {
    $("#auth-error").textContent = error.message;
    $("#auth-error").hidden = false;
  } finally {
    submit.disabled = false;
    submit.removeAttribute("aria-busy");
    if ($("#switch-auth")) $("#switch-auth").disabled = false;
  }
});
$("#sign-out")?.addEventListener("click", async event => {
  await perform(event.currentTarget, async () => {
    await api("/api/auth/logout", "POST", {});
    storage.set(attemptKey, null);
    refreshAccount("discover");
  });
});

const cancelDialog = $("#cancel-dialog");
function confirmCancellation(id) {
  cancelDialog.dataset.orderId = id;
  $("#cancel-copy").textContent = "This cancels every dish in order #" + shortId(id) + ". This can’t be undone.";
  cancelDialog.showModal();
}
$("#confirm-cancel")?.addEventListener("click", async event => {
  const id = cancelDialog.dataset.orderId;
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const result = await api("/api/orders/" + id + "/cancel", "POST", {});
    toast(result.warnings.length ? "Cancellation pending. Retry from your order." : "Order cancelled.", !!result.warnings.length);
  } catch (error) {
    toast(error.message, true);
  } finally {
    cancelDialog.close();
    button.disabled = false;
    await loadTracking();
  }
});
init();
