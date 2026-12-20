"use strict";

const $ = selector => document.querySelector(selector);
const dialog = $("dialog");
const escapeText = text => String(text ?? "").replace(/[&<>"']/g,
  ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[ch]);
const session = typeof BroadcastChannel === "function" ? new BroadcastChannel("tr-session") : null;
session?.addEventListener("message",()=>location.reload());
window.addEventListener("pageshow",e=>{ if (e.persisted) location.reload(); });
let recentOrders=[], restaurants=[], owners=[], section="restaurants", busy=false;
const labels={busy:"Busy",open:"In progress",delivered:"Delivered",cancelled:"Cancelled",pending:"Pending",unknown:"Unverified",draft:"Draft",live:"Live",archived:"Archived",active:"Active",disabled:"Disabled"};
const staff=id=>owners.filter(u=>u.restaurant_id===id);
const shop=id=>restaurants.find(r=>r.id===id);
const pill=status=>`<span class="pill ${status}">${labels[status]}</span>`;
const action=(key,id,text,style="secondary")=>`<button type="button" class="button ${style}" data-action="${key}" data-id="${id}">${text}</button>`;
const avatar=u=>`<span class="avatar">${escapeText(u.username[0].toUpperCase())}</span>`;

async function request(path="/api/platform",payload) {
  const response=await fetch(path,payload ? {method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify(payload)} : {});
  const data=await response.json();
  if (response.status===401 && path==="/api/platform") location.replace("/");
  if (!response.ok) throw new Error(data.error?.message || "Operation failed. Please try again.");
  return data;
}
function notice(message,error=false) {
  const el=$("#notice");
  el.classList.toggle("bad",error);
  el.hidden=!message;
  el.textContent=message;
}
function overview() {
  const live=restaurants.filter(r=>r.status==="live").length;
  const stats=[["Live restaurants",live],["In draft",restaurants.filter(r=>r.status==="draft").length],
    ["Active owners",owners.filter(u=>u.enabled).length],["Available dishes",restaurants.reduce((n,r)=>n+(r.status==="live"?r.sellable:0),0)]];
  $("#overview").innerHTML=stats.map(([label,n])=>`<div><dt>${label}</dt><dd>${n}</dd></div>`).join("");
}
function restaurantRow(r) {
  const minutes=r.delivery_minutes+r.busy_minutes;
  const people=staff(r.id).filter(u=>u.enabled);
  return `<article class="record">
    <div class="identity"><img loading="lazy" alt="" src="${escapeText(r.cover||r.sample||"/assets/mark.svg")}">
      <div><h3>${escapeText(r.name)}</h3><small>${escapeText(r.cuisine)} · ${minutes}–${minutes+10} min${r.busy_minutes ? ` · Busy (+${r.busy_minutes})` : ""}</small></div>
    </div>
    <div class="state">${pill(r.status)}</div>
    <div class="detail"><small>Owner</small>${people.length?escapeText(people[0].username)+(people.length>1?" +"+(people.length-1):""):"Unassigned"}</div>
    <div class="detail"><small>Menu</small>${r.products} ${r.products===1?"dish":"dishes"}</div>
    <div class="detail"><small>Confirmed orders</small>${r.orders}</div>
    ${action("manage",r.id,"Manage")}
  </article>`;
}
function ownerRow(u) {
  return `<article class="record owner-record">
    <div class="identity">${avatar(u)}<h3>${escapeText(u.username)}</h3></div>
    <div class="state">${pill(u.enabled?"active":"disabled")}</div>
    <div class="detail"><small>Restaurant</small>${escapeText(shop(u.restaurant_id)?.name)}</div>
    <div class="owner-actions">${action("reset",u.id,"Reset password","link")}
      ${action(u.enabled?"disable":"enable",u.id,u.enabled?"Disable":"Enable")}</div>
  </article>`;
}
const orderMoney=new Intl.NumberFormat("en-GB",{style:"currency",currency:"TRY"});
const orderDate=new Intl.DateTimeFormat("en-GB",{dateStyle:"medium",timeStyle:"short"});
function orderHistory(term,status) {
  const rows=recentOrders.filter(o=>(!status || status===o.group) &&
    (o.restaurant+" #"+o.ref).toLowerCase().includes(term));
  const count=rows.filter(o=>o.group==="delivered").length;
  const total=rows.reduce((v,o)=>v+(o.group==="delivered"?o.total:0),0);
  const summary=`<p class="history-caption">Latest 100 orders · ${rows.length} shown · ${count} delivered · ${orderMoney.format(total/100)} delivered total</p>`;
  return summary+(rows.map(o=>`<article class="history-entry">
    <div><h3>${escapeText(o.restaurant)}</h3><small>#${escapeText(o.ref)}</small></div>
    <time>${orderDate.format(new Date(o.created_at))}</time>
    <span>${pill(o.group)}</span>
    <strong>${orderMoney.format(o.total/100)}</strong></article>`).join("") ||
      `<div class="empty-state"><h2>No orders found</h2>${term||status?action("clear","","Clear filters"):"New orders will appear here."}</div>`);
}
function draw() {
  const term=$("#query").value.toLowerCase().trim(), status=$("#status").value;
  const matches=(state,...words)=>(!status||status===state)&&words.join(" ").toLowerCase().includes(term);
  if (section==="orders") {
    $("#directory").innerHTML=orderHistory(term,status);
    return;
  }
  const contents=section==="restaurants"
    ? restaurants.filter(r=>matches(status==="busy" && r.busy_minutes && r.status==="live"?"busy":r.status,r.name,r.cuisine,...staff(r.id).map(u=>u.username))).map(restaurantRow)
    : owners.filter(u=>matches(u.enabled?"active":"disabled",u.username,shop(u.restaurant_id)?.name)).map(ownerRow);
  $("#directory").innerHTML=contents.join("") ||
    `<div class="empty-state"><h2>No ${section} found</h2>${term||status?action("clear","","Clear filters"):"Use the add button to get started."}</div>`;
}
function choose(tab) {
  section=tab;
  for (const el of document.querySelectorAll("[data-tab]")) el.ariaPressed=String(tab===el.dataset.tab);
  $("#create").hidden=tab==="orders";
  $("#query").placeholder=tab==="orders"?"Restaurant or order ID":"Find a restaurant or owner";
  const keys=tab==="restaurants"?["live","busy","draft","archived"]:tab==="owners"?["active","disabled"]:
    ["open","delivered","cancelled","pending","unknown"];
  $("#status").innerHTML='<option value="">All statuses</option>'+keys.map(s=>`<option value="${s}">${labels[s]}</option>`).join("");
  $("#query").value="";
  $("#create").textContent=tab==="restaurants"?"+ Add restaurant":"+ Add owner";
  draw();
}
async function refresh(message="") {
  $("#refresh").disabled=true;
  $("#directory").setAttribute("aria-busy","true");
  try {
    ({restaurants,owners,history:recentOrders}=await request());
    for (const order of recentOrders) order.group=["DELIVERED","CANCELLED","PENDING","UNKNOWN"].includes(order.progress)
      ? order.progress.toLowerCase() : "open";
    $("#create").disabled=false;
    overview();
    draw();
    notice(message);
    return true;
  } catch (error) {
    notice((message?message+" ":"")+error.message+" Refresh to load the latest records.",true);
    if (!restaurants.length) $("#directory").innerHTML=action("retry","","Try again");
    return false;
  } finally {
    $("#refresh").disabled=false;
    $("#directory").removeAttribute("aria-busy");
  }
}
function openPanel(title,body) {
  $("#problem").hidden=true;
  $("#editor").innerHTML=`<h2 id="dialog-title" tabindex="-1">${escapeText(title)}</h2>${body}`;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop=0;
  $("#dialog-title").focus({preventScroll:true});
}
function manage(r) {
  const people=staff(r.id);
  const active=people.some(u=>u.enabled);
  const step=!active?"Assign an owner to manage this menu.":!r.sellable?"An owner must add an available dish before publication.":"The menu is ready to publish.";
  openPanel(r.name,`<div class="panel-meta">${pill(r.status)} <span>${r.sellable} available · ${r.products} on menu</span></div>
    <p>${escapeText(r.description)}</p>
    <div class="actions">${action("edit",r.id,"Edit details")}${action("add_owner",r.id,"Add owner")}</div>
    <h3>Restaurant owners</h3>
    ${people.map(u=>`<div class="member">${avatar(u)}<strong>${escapeText(u.username)}</strong>
      ${action(u.enabled?"disable":"enable",u.id,u.enabled?"Disable":"Enable","link")}</div>`).join("")||"<p>No owner assigned yet.</p>"}
    <div class="publication">
      <p>${r.status==="live"?"Archiving hides the restaurant and stops new orders. Existing orders stay accessible.":step}</p>
      <div class="actions">
      ${r.status!=="archived"?action("archive",r.id,"Archive","secondary"):""}
      ${r.status!=="live" && r.sellable && active ? action("publish",r.id,r.status==="draft"?"Publish":"Restore & publish","primary"):""}
      </div>
    </div>`);
}
function edit(r) {
  openPanel(r?"Edit restaurant":"Add restaurant",`<p>${r?"Changes will appear on the restaurant page.":"Start with a draft. Assign an owner and prepare the menu before publishing."}</p>
    <form data-operation="${r?"edit":"create"}" data-id="${r?.id||""}">
      <label for="shop-name">Restaurant name</label>
      <input id="shop-name" name="name" required minlength="2" maxlength="50" value="${escapeText(r?.name)}">
      <label for="cuisine">Cuisine</label>
      <input id="cuisine" name="cuisine" required minlength="2" maxlength="48" placeholder="e.g. Turkish grill" value="${escapeText(r?.cuisine)}">
      <label for="description">Short description</label>
      <textarea id="description" name="description" required maxlength="180" minlength="2">${escapeText(r?.description)}</textarea>
      <label for="minutes">Delivery time in minutes</label>
      <input id="minutes" name="delivery_minutes" type="number" min="5" max="120" required value="${r?.delivery_minutes||25}">
      <small id="range"></small>
      <label for="cover">Cover photo (optional)</label>
      <input id="cover" type="file" accept="image/jpeg,image/webp,image/png">
      <small>Use a landscape JPEG, PNG or WebP. New restaurants can use their first menu photo.</small>
      <button class="button primary submit">${r?"Save changes":"Create draft"}</button>
    </form>`);
  const minutes=$("#minutes");
  minutes.oninput=()=>$("#range").textContent=minutes.validity.valid?
    "Customers see "+minutes.value+"–"+(Number(minutes.value)+10)+" min.":"";
  minutes.oninput();
}
function passwordField(label) {
  return `<label for="new-password">${label}</label><input id="new-password" type="password" name="password" autocomplete="new-password" minlength="3" maxlength="128" required>`;
}
function newOwner(r) {
  if (!restaurants.length) return edit();
  openPanel("Add restaurant owner",`<p>Owners can only manage the restaurant you assign here.</p>
    <form data-operation="add_owner">
      <label for="assignment">Restaurant</label>
      <select id="assignment" required name="id"><option value="">Choose a restaurant</option>
        ${restaurants.map(x=>`<option value="${x.id}" ${x.id===r?.id?"selected":""}>${escapeText(x.name)}</option>`).join("")}</select>
      <label for="owner-name">Username</label>
      <input id="owner-name" name="username" required minlength="3" maxlength="32" autocomplete="off" autocapitalize="none">
      ${passwordField("Initial password")}
      <small>Share the login privately. The owner can change the password after signing in.</small>
      <button class="button primary submit">Create owner account</button>
    </form>`);
}
function confirmAction(key,id) {
  const u=owners.find(x=>x.id===id);
  const r=shop(u?.restaurant_id||id);
  const title={publish:"Publish restaurant",archive:"Archive restaurant",reset:"Reset password",disable:"Disable access",enable:"Enable access",password:"Change password"}[key];
  const detail={
    publish:"Customers will be able to see the menu and place orders.",
    archive:"New orders will stop. The menu, owners and order history will be preserved.",
    disable:"This signs the owner out immediately. Access can be restored later.",
    enable:"The owner can sign in and manage this restaurant again.",
    reset:"The owner will be signed out on all devices. Share their new password privately.",
    password:"Changing your password signs you out on other devices."
  }[key];
  openPanel(title,`<p><strong>${escapeText(u?u.username+" · "+r.name:r?.name)}</strong></p><p>${detail}</p>
    <form data-operation="${key}" data-id="${r?.id||""}">
      ${u?`<input type="hidden" name="owner_id" value="${u.id}">`:""}
      ${key==="password"?'<label for="current">Current password</label><input type="password" id="current" name="current" autocomplete="current-password" required>':""}
      ${key==="reset"||key==="password"?passwordField("New password"):""}
      <button class="button submit ${key==="archive"||key==="disable"?"danger":"primary"}">${title}</button>
    </form>`);
}

dialog.addEventListener("submit",async e=>{
  e.preventDefault();
  if (busy) return;
  const form=e.target, key=form.dataset.operation;
  const payload={action:key,...Object.fromEntries(new FormData(form))};
  if (form.dataset.id) payload.id=form.dataset.id;
  const button=form.querySelector(".submit");
  busy=button.disabled=true;
  button.setAttribute("aria-busy","true");
  $("#problem").hidden=true;
  try {
    if (payload.delivery_minutes) payload.delivery_minutes=Number(payload.delivery_minutes);
    const file=$("#cover")?.files[0];
    if (file) payload.image=await uploadPhoto(file);
    if (key==="password") {
      await request("/api/auth/password",{current:payload.current,password:payload.password});
      session?.postMessage("changed");
      dialog.close();
      notice("Password changed.");
      return;
    }
    const result=await request("/api/platform",payload);
    dialog.close();
    if (key==="create" || key==="add_owner") choose(section);
    const messages={create:"Draft created.",edit:"Restaurant updated.",publish:"Restaurant published.",
      archive:"Restaurant archived.",add_owner:"Owner account created.",reset:"Password reset.",
      disable:"Owner access disabled.",enable:"Owner access restored."};
    if (await refresh(messages[key]) && section==="restaurants" && ["create","edit","add_owner"].includes(key)) {
      manage(shop(result.id));
    }
  } catch (error) {
    $("#problem").textContent=error.message;
    $("#problem").hidden=false;
    $("#problem").scrollIntoView({block:"nearest"});
  } finally {
    busy=button.disabled=false;
    button.removeAttribute("aria-busy");
  }
});
dialog.oncancel=e=>{ if (busy) e.preventDefault(); };
dialog.onclose=()=>{ if (!dialog.open) $("#editor").replaceChildren(); };
$(".close-dialog").onclick=()=>{ if (!busy) dialog.close(); };
$("#query").oninput=draw;
$("#status").onchange=draw;
$("#refresh").onclick=()=>refresh();
$("#create").onclick=()=>section==="restaurants"?edit():newOwner();
$("#change-password").onclick=()=>{ $("#account-menu").open=false; confirmAction("password"); };
$("#sign-out").onclick=async()=>{
  try {
    await request("/api/auth/logout",{});
    session?.postMessage("changed");
    location.replace("/");
  } catch(e) { notice(e.message,true); }
};
document.addEventListener("click",e=>{
  if (!$("#account-menu").contains(e.target)) $("#account-menu").open=false;
  const b=e.target.closest("button");
  if (!b || busy) return;
  const {tab,action:key,id}=b.dataset;
  if (tab) { notice(""); choose(tab); }
  if (!key) return;
  if (key==="clear") choose(section);
  else if (key==="retry") refresh();
  else if (key==="manage") manage(shop(id));
  else if (key==="edit") edit(shop(id));
  else if (key==="add_owner") newOwner(shop(id));
  else confirmAction(key,id);
});
choose(section);
refresh();
